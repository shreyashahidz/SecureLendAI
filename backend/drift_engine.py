import sqlite3
import numpy as np
from .database import create_connection

def compute_drift_score(borrower_id: int):
    """
    Computes a drift score for a borrower based on session-to-session percentage 
    changes in declared financial metrics. Higher scores indicate consistent 
    directional movement (e.g., constantly inflating income) rather than random fluctuation.
    
    Returns a dictionary with the overall drift_score (0-100) and a breakdown per field.
    """
    conn = create_connection()
    if conn is None:
        raise Exception("Database connection failed")
        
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
        # Cannot compute drift with fewer than 2 sessions
        return {
            "drift_score": 0.0,
            "breakdown": {
                "income_drift": 0.0,
                "turnover_drift": 0.0,
                "cashflow_drift": 0.0
            },
            "session_count": len(rows),
            "message": "Insufficient data to compute drift"
        }
        
    # Extract data series
    incomes = [row[1] for row in rows]
    turnovers = [row[2] if row[2] is not None else 0 for row in rows]
    cashflows = [row[3] if row[3] is not None else 0 for row in rows]
    
    def calculate_field_drift(values):
        if not values or all(v == 0 for v in values):
            return 0.0
            
        pct_changes = []
        for i in range(1, len(values)):
            prev = values[i-1]
            curr = values[i]
            if prev == 0:
                # Avoid division by zero, treat as 0% change if both are 0, else 100%
                pct_change = 0 if curr == 0 else 1.0 
            else:
                pct_change = (curr - prev) / prev
            pct_changes.append(pct_change)
            
        # We want to detect consistent directional movement.
        # If changes are random (e.g., +1%, -1%, +0.5%), the sum/mean is close to 0.
        # If changes are consistent (e.g., +2%, +3%, +2%), the sum/mean is high and all positive.
        # We'll use the ratio of the sum of changes to the sum of absolute changes.
        # This gives a value between -1 and 1. 
        # A value of 1 means all changes were positive. A value of -1 means all were negative.
        # A value near 0 means fluctuations canceled out.
        
        sum_changes = sum(pct_changes)
        sum_abs_changes = sum(abs(x) for x in pct_changes)
        
        if sum_abs_changes == 0:
            return 0.0
            
        # Directional consistency (0 to 1)
        consistency = abs(sum_changes) / sum_abs_changes
        
        # We also care about the magnitude. Tiny consistent drifts (0.01% every time) 
        # might just be rounding. We scale by the average absolute change.
        avg_abs_change = sum_abs_changes / len(pct_changes)
        
        # If average change per session is > 1%, we consider it more significant.
        # We cap the magnitude multiplier at 1.0 (reached at e.g., 5% avg change)
        magnitude_factor = min(avg_abs_change / 0.05, 1.0)
        
        # Combine consistency and magnitude (scale 0-100)
        field_score = consistency * magnitude_factor * 100
        return field_score
        
    income_drift = calculate_field_drift(incomes)
    turnover_drift = calculate_field_drift(turnovers)
    cashflow_drift = calculate_field_drift(cashflows)
    
    # Calculate overall score (weighted average, or max. Let's use average for now)
    overall_score = (income_drift + turnover_drift + cashflow_drift) / 3.0
    
    return {
        "drift_score": round(overall_score, 2),
        "breakdown": {
            "income_drift": round(income_drift, 2),
            "turnover_drift": round(turnover_drift, 2),
            "cashflow_drift": round(cashflow_drift, 2)
        },
        "session_count": len(rows),
        "message": "Drift computed successfully"
    }
