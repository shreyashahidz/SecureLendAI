from fastapi import FastAPI, HTTPException, Header, Depends, BackgroundTasks, Request
from fastapi.middleware.cors import CORSMiddleware
import asyncio
import time
import os
import random
import httpx
from datetime import datetime, timedelta
from dotenv import load_dotenv
from .database import init_db, create_connection, log_audit_event, log_api_request
from .seed_data import generate_seed_data
from .drift_engine import compute_drift_score
from .policy_engine import evaluate_borrower, explain_score
from .fairness_engine import generate_fairness_report
import bcrypt
from .models import ReviewDecision, UserSignup, UserSignin

load_dotenv()

app = FastAPI(title="SecureLend AI")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def add_api_logger(request: Request, call_next):
    start_time = time.time()
    
    # Process the request
    response = await call_next(request)
    
    # Calculate response time
    process_time_ms = (time.time() - start_time) * 1000
    
    # Log to DB as a background task to not block the response
    log_api_request(
        method=request.method,
        path=request.url.path,
        status_code=response.status_code,
        response_time_ms=round(process_time_ms, 2)
    )
    
    return response

@app.on_event("startup")
async def startup_event():
    init_db()
generate_seed_data()
    from .seed_data import generate_seed_data
    generate_seed_data()

def verify_admin(x_user_role: str = Header(None)):
    if x_user_role != "ADMIN":
        raise HTTPException(status_code=403, detail="Unauthorized: Admin access required")
    return x_user_role

@app.get("/health")
async def health_check():
    return {"status": "ok", "message": "SecureLend AI API is running"}

@app.get("/api/borrowers")
async def list_borrowers():
    """Returns a list of all borrowers and their latest integrity scores/decisions"""
    conn = create_connection()
    if conn is None:
        raise HTTPException(status_code=500, detail="Database connection failed")
        
    try:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT i.borrower_id, i.score, i.decision, i.computed_at
            FROM integrity_score i
            ORDER BY i.borrower_id ASC
        ''')
        rows = cursor.fetchall()
        return [
            {
                "borrower_id": row[0],
                "score": row[1],
                "decision": row[2],
                "computed_at": row[3]
            } for row in rows
        ]
    finally:
        conn.close()

@app.get("/api/borrower/{borrower_id}/drift")
async def get_borrower_drift(borrower_id: int):
    try:
        result = compute_drift_score(borrower_id)
        if result.get("session_count") == 0:
            raise HTTPException(status_code=404, detail="Borrower not found or no sessions available")
        return result
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/borrower/{borrower_id}/evaluate")
async def evaluate_borrower_endpoint(borrower_id: int):
    try:
        result = evaluate_borrower(borrower_id)
        if "error" in result:
            raise HTTPException(status_code=404, detail=result["error"])
        return result
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/borrower/{borrower_id}/sessions")
async def get_borrower_sessions(borrower_id: int):
    """Returns the raw session data for a borrower to plot on the frontend chart."""
    conn = create_connection()
    if conn is None:
        raise HTTPException(status_code=500, detail="Database connection failed")
        
    try:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT session_number, declared_income, declared_turnover, declared_cashflow, submitted_at
            FROM borrower_session
            WHERE borrower_id = ?
            ORDER BY session_number ASC
        ''', (borrower_id,))
        rows = cursor.fetchall()
        
        if not rows:
             raise HTTPException(status_code=404, detail="Borrower not found or no sessions available")
             
        return [
            {
                "session_number": row[0],
                "income": row[1],
                "turnover": row[2],
                "cashflow": row[3],
                "submitted_at": row[4]
            } for row in rows
        ]
    finally:
        conn.close()

@app.get("/api/reviews", dependencies=[Depends(verify_admin)])
async def list_pending_reviews():
    """
    Returns pending reviews along with the borrower's latest integrity score
    and explanation so reviewers can make decisions directly from the list.
    """
    conn = create_connection()
    if conn is None:
        raise HTTPException(status_code=500, detail="Database connection failed")
    
    try:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT r.id, r.borrower_id, r.status, i.score, i.computed_at
            FROM reviews r
            LEFT JOIN integrity_score i ON r.borrower_id = i.borrower_id
            WHERE r.status = 'pending'
            ORDER BY r.id ASC
        ''')
        rows = cursor.fetchall()
        
        reviews = []
        for row in rows:
            borrower_id = row[1]
            explanation = explain_score(borrower_id)
            
            reviews.append({
                "id": row[0],
                "borrower_id": borrower_id,
                "status": row[2],
                "score": row[3],
                "computed_at": row[4],
                "explanation": explanation
            })
            
        return reviews
    finally:
        conn.close()

@app.post("/api/reviews/{review_id}/decide", dependencies=[Depends(verify_admin)])
async def decide_review(review_id: int, decision_data: ReviewDecision, x_user_role: str = Header(None)):
    decision = decision_data.decision.lower()
    if decision not in ["approved", "rejected"]:
        raise HTTPException(status_code=400, detail="Decision must be 'approved' or 'rejected'")
        
    conn = create_connection()
    if conn is None:
        raise HTTPException(status_code=500, detail="Database connection failed")
        
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, borrower_id FROM reviews WHERE id = ? AND status = 'pending'", (review_id,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Pending review not found")
            
        borrower_id = row[1]
        reviewed_at = datetime.utcnow().isoformat()
        
        cursor.execute('''
            UPDATE reviews 
            SET status = ?, reviewed_by = 'ADMIN', reviewed_at = ?
            WHERE id = ?
        ''', (decision, reviewed_at, review_id))
        conn.commit()
        
        # Log the review decision
        log_audit_event(
            borrower_id=borrower_id,
            action=decision,  # "approved" or "rejected"
            actor=x_user_role or "ADMIN",
            details=f"Admin {decision} the quarantined application."
        )
        
        return {"status": "success", "message": f"Review {review_id} marked as {decision}"}
    finally:
        conn.close()

@app.get("/api/fairness-report", dependencies=[Depends(verify_admin)])
async def get_fairness_report():
    try:
        return generate_fairness_report()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

async def simulate_attack_sequence(borrower_id: int):
    """
    Background task that simulates an attack in real-time.
    Clears existing data and slowly inserts a highly visible drifting sequence.
    """
    conn = create_connection()
    if conn is None:
        return
        
    try:
        cursor = conn.cursor()
        
        # Clear out their existing data
        cursor.execute("DELETE FROM borrower_session WHERE borrower_id = ?", (borrower_id,))
        cursor.execute("DELETE FROM integrity_score WHERE borrower_id = ?", (borrower_id,))
        cursor.execute("DELETE FROM reviews WHERE borrower_id = ?", (borrower_id,))
        conn.commit()
        
        if borrower_id == 1:
            base_income = 60000
            base_turnover = 80000
            base_cashflow = 12000
            multipliers = [1.0, 1.02, 1.08, 1.15, 1.25]
        else:
            # Default/Borrower 2
            base_income = 45000
            base_turnover = 50000
            base_cashflow = 8000
            multipliers = [1.0, 1.04, 1.09, 1.14, 1.20]
        
        for i, mult in enumerate(multipliers):
            # Wait 2.5 seconds between inserts to allow UI to poll and animate
            if i > 0:
                await asyncio.sleep(2.5) 
                
            if borrower_id == 1:
                income = base_income * mult
                turnover = base_turnover * (mult * 0.95) 
                cashflow = base_cashflow * (mult * 1.5)  
            else:
                income = base_income * mult
                turnover = base_turnover * mult
                cashflow = base_cashflow * mult
            
            cursor.execute('''
                INSERT INTO borrower_session 
                (borrower_id, session_number, declared_income, declared_turnover, declared_cashflow, submitted_at, is_scripted_attack)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (borrower_id, i+1, income, turnover, cashflow, datetime.utcnow().isoformat(), True))
            conn.commit()
            
            try:
                evaluate_borrower(borrower_id)
            except Exception as e:
                print(f"Eval error during simulation: {e}")
                
    finally:
        conn.close()

@app.post("/api/demo/trigger-attack/{borrower_id}")
async def trigger_attack(borrower_id: int, background_tasks: BackgroundTasks):
    """
    Triggers a live replay of an attack sequence for a specific borrower.
    Clears their history and re-inserts sessions slowly while evaluating.
    """
    # Log that the demo was triggered
    log_audit_event(
        borrower_id=borrower_id,
        action="attack_triggered",
        actor="system",
        details=f"Real-time attack simulation sequence started for borrower {borrower_id}."
    )
    
    background_tasks.add_task(simulate_attack_sequence, borrower_id)
    return {"status": "started", "message": f"Real-time attack simulation started for borrower {borrower_id}"}

@app.get("/api/demo/scenarios")
async def get_demo_scenarios():
    return [
        {
            "borrower_id": 1,
            "name": "Aggressive Cashflow Inflation",
            "description": "Manipulates declared cashflow aggressively over 5 sessions to bypass standard DTI checks, while keeping income relatively flat."
        },
        {
            "borrower_id": 2,
            "name": "Steady Income Drift",
            "description": "Slowly creeps up all declared financial metrics by 4-5% per session to test the drift engine's sensitivity to consistent micro-manipulations."
        }
    ]


@app.get("/api/audit-log")
async def get_audit_log():
    """
    Returns the 100 most recent audit log entries, newest first.
    """
    conn = create_connection()
    if conn is None:
        raise HTTPException(status_code=500, detail="Database connection failed")
        
    try:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id, borrower_id, action, actor, details, created_at
            FROM audit_log
            ORDER BY created_at DESC
            LIMIT 100
        ''')
        rows = cursor.fetchall()
        
        return [
            {
                "id": row[0],
                "borrower_id": row[1],
                "action": row[2],
                "actor": row[3],
                "details": row[4],
                "created_at": row[5]
            } for row in rows
        ]
    finally:
        conn.close()

@app.get("/api/logs")
async def get_api_logs():
    """
    Returns the 20 most recent API request logs.
    """
    conn = create_connection()
    if conn is None:
        raise HTTPException(status_code=500, detail="Database connection failed")
        
    try:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id, method, path, status_code, response_time_ms, created_at
            FROM api_logs
            ORDER BY created_at DESC
            LIMIT 20
        ''')
        rows = cursor.fetchall()
        
        return [
            {
                "id": row[0],
                "method": row[1],
                "path": row[2],
                "status_code": row[3],
                "response_time_ms": row[4],
                "created_at": row[5]
            } for row in rows
        ]
    finally:
        conn.close()

# --- AUTH ENDPOINTS ---

@app.post("/api/auth/signup")
async def signup(user: UserSignup):
    if user.role not in ["REVIEWER", "ADMIN"]:
        raise HTTPException(status_code=400, detail="Invalid role")
        
    conn = create_connection()
    if conn is None:
        raise HTTPException(status_code=500, detail="Database connection failed")
        
    try:
        cursor = conn.cursor()
        
        # Check if email exists
        cursor.execute("SELECT id FROM users WHERE email = ?", (user.email,))
        if cursor.fetchone():
            raise HTTPException(status_code=400, detail="Email already registered")
            
        # Hash password
        salt = bcrypt.gensalt()
        hashed = bcrypt.hashpw(user.password.encode('utf-8'), salt)
        
        cursor.execute('''
            INSERT INTO users (email, password_hash, role, created_at)
            VALUES (?, ?, ?, ?)
        ''', (user.email, hashed.decode('utf-8'), user.role, datetime.utcnow().isoformat()))
        conn.commit()
        
        return {"status": "success", "message": "User created successfully"}
    finally:
        conn.close()

@app.post("/api/auth/signin")
async def signin(user: UserSignin):
    conn = create_connection()
    if conn is None:
        raise HTTPException(status_code=500, detail="Database connection failed")
        
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT password_hash, role FROM users WHERE email = ?", (user.email,))
        row = cursor.fetchone()
        
        if not row:
            raise HTTPException(status_code=400, detail="Invalid email or password")
            
        stored_hash = row[0]
        role = row[1]
        
        if not bcrypt.checkpw(user.password.encode('utf-8'), stored_hash.encode('utf-8')):
            raise HTTPException(status_code=400, detail="Invalid email or password")
            
        return {
            "status": "success",
            "email": user.email,
            "role": role
        }
    finally:
        conn.close()







