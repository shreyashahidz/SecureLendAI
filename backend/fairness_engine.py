import sqlite3
from .database import create_connection

def generate_fairness_report():
    """
    Generates a fairness report comparing the QUARANTINE rate for 'thin-file' borrowers
    (less than 3 sessions) vs. standard borrowers (3 or more sessions).
    Flags if the gap exceeds a certain threshold.
    """
    conn = create_connection()
    if conn is None:
        raise Exception("Database connection failed")
        
    try:
        cursor = conn.cursor()
        
        # 1. Get the session counts for all borrowers who have an integrity score
        cursor.execute('''
            SELECT i.borrower_id, i.decision, COUNT(b.id) as session_count
            FROM integrity_score i
            JOIN borrower_session b ON i.borrower_id = b.borrower_id
            GROUP BY i.borrower_id
        ''')
        
        rows = cursor.fetchall()
    finally:
        conn.close()
        
    if not rows:
        return {
            "status": "insufficient_data",
            "message": "No evaluated borrowers found."
        }
        
    thin_file_count = 0
    thin_file_quarantined = 0
    
    standard_count = 0
    standard_quarantined = 0
    
    for row in rows:
        decision = row[1]
        session_count = row[2]
        
        # A "thin-file" borrower has less than 3 sessions
        is_thin_file = session_count < 3
        is_quarantined = (decision == 'QUARANTINE')
        
        if is_thin_file:
            thin_file_count += 1
            if is_quarantined:
                thin_file_quarantined += 1
        else:
            standard_count += 1
            if is_quarantined:
                standard_quarantined += 1
                
    # Calculate rates
    thin_file_rate = (thin_file_quarantined / thin_file_count) if thin_file_count > 0 else 0.0
    standard_rate = (standard_quarantined / standard_count) if standard_count > 0 else 0.0
    
    thin_file_rate_pct = round(thin_file_rate * 100, 2)
    standard_rate_pct = round(standard_rate * 100, 2)
    
    gap_pct = round(abs(thin_file_rate_pct - standard_rate_pct), 2)
    
    # Let's say a gap of more than 15% is flagged
    THRESHOLD_PCT = 15.0
    is_flagged = gap_pct > THRESHOLD_PCT
    
    return {
        "status": "success",
        "thin_file": {
            "total": thin_file_count,
            "quarantined": thin_file_quarantined,
            "rate_pct": thin_file_rate_pct
        },
        "standard": {
            "total": standard_count,
            "quarantined": standard_quarantined,
            "rate_pct": standard_rate_pct
        },
        "gap_pct": gap_pct,
        "flagged": is_flagged,
        "threshold_pct": THRESHOLD_PCT,
        "message": f"Gap exceeds threshold of {THRESHOLD_PCT}%" if is_flagged else "Gap is within acceptable limits"
    }
