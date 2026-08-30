import sqlite3
from datetime import datetime
from .database import create_connection, log_audit_event
from .drift_engine import compute_drift_score

def explain_score(borrower_id: int) -> str:
    """
    Generates a plain English explanation of the drift by looking at the top 2 fields 
    with the highest drift.
    """
    conn = create_connection()
    if conn is None:
        return "Database error."
    try:
        cursor = conn.cursor()
        cursor.execute('''
            SELECT session_number, declared_income, declared_turnover, declared_cashflow
            FROM borrower_session
            WHERE borrower_id = ?
            ORDER BY session_number ASC
        ''', (borrower_id,))
        rows = cursor.fetchall()
    finally:
        conn.close()

    if not rows or len(rows) < 2:
        return "Insufficient data to provide an explanation."

    first = rows[0]
    last = rows[-1]
    num_sessions = len(rows)

    def pct_change(f, l):
        if f is None or f == 0:
            return 0 if (l is None or l == 0) else 100.0
        return ((l - f) / f) * 100.0

    changes = {
        "income": pct_change(first[1], last[1]),
        "turnover": pct_change(first[2], last[2]),
        "cashflow": pct_change(first[3], last[3]),
    }

    drift_result = compute_drift_score(borrower_id)
    if drift_result.get("session_count", 0) < 2:
        return "Insufficient data to provide an explanation."
        
    breakdown = drift_result.get("breakdown", {})
    drifts = {
        "income": breakdown.get("income_drift", 0),
        "turnover": breakdown.get("turnover_drift", 0),
        "cashflow": breakdown.get("cashflow_drift", 0),
    }

    # Sort fields by highest drift score descending
    sorted_fields = sorted(drifts.keys(), key=lambda k: drifts[k], reverse=True)
    f1 = sorted_fields[0]
    f2 = sorted_fields[1]

    if drifts[f1] < 5:
        return "Financials are stable across sessions."

    c1 = changes[f1]
    d1 = "increased" if c1 >= 0 else "decreased"
    
    c2 = changes[f2]
    d2 = "increased" if c2 >= 0 else "decreased"

    text = f"Declared {f1} {d1} {abs(c1):.0f}% over {num_sessions} sessions"

    # If the second field moved significantly less than the main field or very little overall
    if abs(c2) < abs(c1) * 0.2 or abs(c2) < 2:
        text += f" with no supporting change in {f2}."
    else:
        text += f", and {f2} {d2} {abs(c2):.0f}%."

    return text

def evaluate_borrower(borrower_id: int):
    """
    Evaluates a borrower's integrity based on their drift score and other potential signals.
    Returns an Agent Integrity Score (0-100) and a decision (ALLOW, MONITOR, QUARANTINE).
    Higher integrity score is better. High drift means low integrity.
    Saves the result to the integrity_score table.
    """
    # 1. Gather signals
    drift_result = compute_drift_score(borrower_id)
    
    if drift_result["session_count"] == 0:
        return {
            "error": "Borrower not found or no sessions available"
        }
        
    drift_score = drift_result["drift_score"]
    
    # 2. Compute Agent Integrity Score (0-100)
    integrity_score = max(0.0, 100.0 - drift_score)
    integrity_score = round(integrity_score, 2)
    
    # 3. Determine decision
    if integrity_score >= 70:
        decision = "ALLOW"
    elif integrity_score >= 40:
        decision = "MONITOR"
    else:
        decision = "QUARANTINE"
        
    computed_at = datetime.utcnow().isoformat()
    
    # Generate explanation
    explanation = explain_score(borrower_id)
    
    # 4. Save to database
    conn = create_connection()
    if conn is not None:
        try:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO integrity_score (borrower_id, score, decision, computed_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(borrower_id) DO UPDATE SET
                    score=excluded.score,
                    decision=excluded.decision,
                    computed_at=excluded.computed_at
            ''', (borrower_id, integrity_score, decision, computed_at))
            
            # If decision is QUARANTINE, automatically create a pending review
            if decision == "QUARANTINE":
                # Check if a pending review already exists to avoid duplicates
                cursor.execute('''
                    SELECT id FROM reviews 
                    WHERE borrower_id = ? AND status = 'pending'
                ''', (borrower_id,))
                
                if not cursor.fetchone():
                    cursor.execute('''
                        INSERT INTO reviews (borrower_id, status)
                        VALUES (?, 'pending')
                    ''', (borrower_id,))
                    
            conn.commit()
            
            # Log the evaluation
            log_audit_event(
                borrower_id=borrower_id,
                action="evaluate",
                actor="system",
                details=f"Evaluated borrower. Score: {integrity_score}. Decision: {decision}."
            )
            
        except sqlite3.Error as e:
            print(f"Database error: {e}")
        finally:
            conn.close()
            
    return {
        "borrower_id": borrower_id,
        "integrity_score": integrity_score,
        "decision": decision,
        "explanation": explanation,
        "computed_at": computed_at,
        "signals": {
            "drift_score": drift_score
        }
    }

