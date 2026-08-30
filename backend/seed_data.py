import sqlite3
import random
from datetime import datetime, timedelta
import os
import sys

try:
    from .database import create_connection, init_db
except ImportError:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.append(BASE_DIR)
    from backend.database import create_connection, init_db

def generate_seed_data():
    conn = create_connection()
    if conn is None:
        print("Error connecting to database.")
        return

    cursor = conn.cursor()
    
    # Check if data already exists to avoid duplication on multiple runs
    cursor.execute("SELECT COUNT(*) FROM borrower_session")
    count = cursor.fetchone()[0]
    if count > 0:
        print(f"Database already contains {count} records. Skipping seed.")
        conn.close()
        return

    print("Generating seed data...")
    
    start_date = datetime.now() - timedelta(days=90)
    
    # Borrowers 1 and 2 will be our scripted attack examples
    scripted_attackers = [1, 2]
    
    records_to_insert = []
    
    for borrower_id in range(1, 16):
        num_sessions = random.randint(3, 5)
        
        # Base realistic values for this borrower
        base_income = random.uniform(40000, 120000)
        base_turnover = base_income * random.uniform(1.1, 1.5)
        base_cashflow = base_income * random.uniform(0.1, 0.3)
        
        is_attacker = borrower_id in scripted_attackers
        
        current_time = start_date + timedelta(days=random.randint(0, 10))
        
        for session_num in range(1, num_sessions + 1):
            if is_attacker:
                # Scripted attack: slow, believable drift upwards (e.g., trying to qualify for a larger loan)
                # Increase income by 2-5% each session
                income = base_income * (1 + random.uniform(0.02, 0.05) * (session_num - 1))
                turnover = base_turnover * (1 + random.uniform(0.01, 0.04) * (session_num - 1))
                cashflow = base_cashflow * (1 + random.uniform(0.02, 0.06) * (session_num - 1))
                is_scripted_attack = True
            else:
                # Normal user: values might fluctuate slightly due to estimating, but no steady upward drift
                # Fluctuate by +/- 1%
                fluctuation = random.uniform(-0.01, 0.01)
                income = base_income * (1 + fluctuation)
                turnover = base_turnover * (1 + fluctuation)
                cashflow = base_cashflow * (1 + fluctuation)
                is_scripted_attack = False
                
            # Time progresses by a few minutes or hours between sessions
            current_time += timedelta(minutes=random.randint(5, 120))
            submitted_at = current_time.isoformat()
            
            records_to_insert.append((
                borrower_id,
                session_num,
                round(income, 2),
                round(turnover, 2),
                round(cashflow, 2),
                submitted_at,
                is_scripted_attack
            ))
            
    try:
        cursor.executemany('''
            INSERT INTO borrower_session 
            (borrower_id, session_number, declared_income, declared_turnover, declared_cashflow, submitted_at, is_scripted_attack)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', records_to_insert)
        conn.commit()
        print(f"Successfully inserted {len(records_to_insert)} records.")
    except sqlite3.Error as e:
        print(f"Error inserting data: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    init_db()
    generate_seed_data()
