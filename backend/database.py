import sqlite3
from sqlite3 import Error
import os
from datetime import datetime

# On Vercel, only /tmp is writable. Locally, use the project folder.
if os.environ.get("VERCEL"):
    DB_PATH = "/tmp/securelend.db"
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.environ.get("VERCEL"):
    DB_PATH = "/tmp/securelend.db"
else:
    DB_PATH = os.path.join(BASE_DIR, 'securelend.db')
    DB_PATH = os.path.join(BASE_DIR, 'securelend.db')

def create_connection():
    """ create a database connection to the SQLite database """
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH)
        return conn
    except Error as e:
        print(e)
    return conn

def log_audit_event(borrower_id: int, action: str, actor: str, details: str):
    conn = create_connection()
    if conn is not None:
        try:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO audit_log (borrower_id, action, actor, details, created_at)
                VALUES (?, ?, ?, ?, ?)
            ''', (borrower_id, action, actor, details, datetime.utcnow().isoformat()))
            conn.commit()
        except Error as e:
            print(f"Audit log error: {e}")
        finally:
            conn.close()

def log_api_request(method: str, path: str, status_code: int, response_time_ms: float):
    conn = create_connection()
    if conn is not None:
        try:
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO api_logs (method, path, status_code, response_time_ms, created_at)
                VALUES (?, ?, ?, ?, ?)
            ''', (method, path, status_code, response_time_ms, datetime.utcnow().isoformat()))
            conn.commit()
        except Error as e:
            print(f"API log DB error: {e}")
        finally:
            conn.close()

def init_db():
    """ Initialize the database tables if they do not exist """
    conn = create_connection()
    if conn is not None:
        try:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS borrower_session (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    borrower_id INTEGER NOT NULL,
                    session_number INTEGER NOT NULL,
                    declared_income REAL NOT NULL,
                    declared_turnover REAL,
                    declared_cashflow REAL,
                    submitted_at TEXT NOT NULL,
                    is_scripted_attack BOOLEAN NOT NULL
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS integrity_score (
                    borrower_id INTEGER PRIMARY KEY,
                    score REAL NOT NULL,
                    decision TEXT NOT NULL,
                    computed_at TEXT NOT NULL
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS reviews (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    borrower_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    reviewed_by TEXT,
                    reviewed_at TEXT
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    borrower_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    details TEXT,
                    created_at TEXT NOT NULL
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS api_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    method TEXT NOT NULL,
                    path TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    response_time_ms REAL NOT NULL,
                    created_at TEXT NOT NULL
                )
            ''')
            
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            ''')
            
            # Dropping otps as we no longer need it, or we just leave it and not use it.
            conn.commit()
        except Error as e:
            print(f"Error initializing DB: {e}")
        finally:
            conn.close()
