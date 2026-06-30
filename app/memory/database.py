import sqlite3
import os
import json
import time
import random
import string
import threading
from typing import Dict, List, Optional, Any
from app.config import config
from app.utils.logger import create_module_logger

logger = create_module_logger("database")

# Ensure data directory exists
db_dir = os.path.dirname(config.app.database_path)
if db_dir and not os.path.exists(db_dir):
    os.makedirs(db_dir, exist_ok=True)

_db_lock = threading.Lock()
_conn: Optional[sqlite3.Connection] = None

def get_connection() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(config.app.database_path, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        
        # WAL mode & foreign keys optimizations
        with _db_lock:
            _conn.execute("PRAGMA journal_mode = WAL")
            _conn.execute("PRAGMA foreign_keys = ON")
            
    return _conn

def init_schema():
    logger.info("Initializing database schema...")
    conn = get_connection()
    with _db_lock:
        # Sessions table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                channel_id TEXT,
                thread_ts TEXT,
                session_type TEXT NOT NULL DEFAULT 'dm',
                created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                last_activity INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                metadata TEXT
            )
        """)

        # Messages table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                slack_ts TEXT,
                thread_ts TEXT,
                created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                metadata TEXT,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
            )
        """)

        # Scheduled tasks table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scheduled_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                thread_ts TEXT,
                task_description TEXT NOT NULL,
                cron_expression TEXT,
                scheduled_time INTEGER,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                executed_at INTEGER,
                metadata TEXT
            )
        """)

        # Pairing codes for DM security
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pairing_codes (
                code TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                expires_at INTEGER NOT NULL,
                approved INTEGER NOT NULL DEFAULT 0
            )
        """)

        # Approved users for DM access
        conn.execute("""
            CREATE TABLE IF NOT EXISTS approved_users (
                user_id TEXT PRIMARY KEY,
                approved_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                approved_by TEXT
            )
        """)

        # Create indexes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_created ON messages(created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_channel ON sessions(channel_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_scheduled_tasks_status ON scheduled_tasks(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pairing_codes_user ON pairing_codes(user_id)")
        
        conn.commit()
    logger.info("Database schema initialized")

# Run schema initialization automatically on import
init_schema()

def initialize_database() -> None:
    # Schema is initialized automatically when module is imported.
    # Exists for explicit initialization matching the main entry point.
    logger.info("Database ready")

# ============================================
# Session Management
# ============================================

def get_or_create_session(
    user_id: str,
    channel_id: Optional[str],
    thread_ts: Optional[str]
) -> Dict[str, Any]:
    # Generate session ID based on context
    if thread_ts:
        session_id = f"thread:{channel_id}:{thread_ts}"
        session_type = "thread"
    elif channel_id and not channel_id.startswith("D"):
        session_id = f"channel:{channel_id}"
        session_type = "channel"
    else:
        session_id = f"dm:{user_id}"
        session_type = "dm"

    conn = get_connection()
    with _db_lock:
        cursor = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
        row = cursor.fetchone()

        if row:
            # Update last activity
            conn.execute(
                "UPDATE sessions SET last_activity = strftime('%s', 'now') WHERE id = ?",
                (session_id,)
            )
            conn.commit()
            
            metadata = json.loads(row["metadata"]) if row["metadata"] else None
            return {
                "id": row["id"],
                "userId": row["user_id"],
                "channelId": row["channel_id"],
                "threadTs": row["thread_ts"],
                "sessionType": row["session_type"],
                "createdAt": row["created_at"],
                "lastActivity": int(time.time()),
                "metadata": metadata
            }

        # Create new session
        conn.execute(
            "INSERT INTO sessions (id, user_id, channel_id, thread_ts, session_type) VALUES (?, ?, ?, ?, ?)",
            (session_id, user_id, channel_id, thread_ts, session_type)
        )
        conn.commit()

    now = int(time.time())
    return {
        "id": session_id,
        "userId": user_id,
        "channelId": channel_id,
        "threadTs": thread_ts,
        "sessionType": session_type,
        "createdAt": now,
        "lastActivity": now,
        "metadata": None
    }

def get_session(session_id: str) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    with _db_lock:
        cursor = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
        row = cursor.fetchone()
        
    if not row:
        return None

    metadata = json.loads(row["metadata"]) if row["metadata"] else None
    return {
        "id": row["id"],
        "userId": row["user_id"],
        "channelId": row["channel_id"],
        "threadTs": row["thread_ts"],
        "sessionType": row["session_type"],
        "createdAt": row["created_at"],
        "lastActivity": row["last_activity"],
        "metadata": metadata
    }

# ============================================
# Message History
# ============================================

def add_message(
    session_id: str,
    role: str,
    content: str,
    slack_ts: Optional[str] = None,
    thread_ts: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    conn = get_connection()
    meta_str = json.dumps(metadata) if metadata else None
    
    with _db_lock:
        cursor = conn.execute(
            "INSERT INTO messages (session_id, role, content, slack_ts, thread_ts, metadata) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, role, content, slack_ts, thread_ts, meta_str)
        )
        conn.commit()
        last_id = cursor.lastrowid

    return {
        "id": last_id,
        "sessionId": session_id,
        "role": role,
        "content": content,
        "slackTs": slack_ts,
        "threadTs": thread_ts,
        "createdAt": int(time.time()),
        "metadata": metadata
    }

def get_session_history(
    session_id: str,
    limit: int = config.app.max_history_messages
) -> List[Dict[str, Any]]:
    conn = get_connection()
    with _db_lock:
        cursor = conn.execute(
            "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at DESC LIMIT ?",
            (session_id, limit)
        )
        rows = cursor.fetchall()

    messages = []
    for row in rows:
        metadata = json.loads(row["metadata"]) if row["metadata"] else None
        messages.append({
            "id": row["id"],
            "sessionId": row["session_id"],
            "role": row["role"],
            "content": row["content"],
            "slackTs": row["slack_ts"],
            "threadTs": row["thread_ts"],
            "createdAt": row["created_at"],
            "metadata": metadata
        })
        
    messages.reverse()
    return messages

def get_thread_messages(channel_id: str, thread_ts: str) -> List[Dict[str, Any]]:
    session_id = f"thread:{channel_id}:{thread_ts}"
    return get_session_history(session_id, 100)

def clear_session_history(session_id: str) -> None:
    conn = get_connection()
    with _db_lock:
        conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        conn.commit()
    logger.info(f"Cleared history for session: {session_id}")

# ============================================
# Scheduled Tasks
# ============================================

def create_scheduled_task(
    user_id: str,
    channel_id: str,
    task_description: str,
    scheduled_time: Optional[int] = None,
    cron_expression: Optional[str] = None,
    thread_ts: Optional[str] = None
) -> Dict[str, Any]:
    conn = get_connection()
    with _db_lock:
        cursor = conn.execute(
            "INSERT INTO scheduled_tasks (user_id, channel_id, thread_ts, task_description, cron_expression, scheduled_time) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, channel_id, thread_ts, task_description, cron_expression, scheduled_time)
        )
        conn.commit()
        last_id = cursor.lastrowid

    return {
        "id": last_id,
        "userId": user_id,
        "channelId": channel_id,
        "threadTs": thread_ts,
        "taskDescription": task_description,
        "cronExpression": cron_expression,
        "scheduledTime": scheduled_time,
        "status": "pending",
        "createdAt": int(time.time()),
        "executedAt": None,
        "metadata": None
    }

def get_pending_tasks() -> List[Dict[str, Any]]:
    conn = get_connection()
    now = int(time.time())
    with _db_lock:
        cursor = conn.execute(
            "SELECT * FROM scheduled_tasks WHERE status = 'pending' AND (scheduled_time IS NULL OR scheduled_time <= ?) ORDER BY scheduled_time ASC",
            (now,)
        )
        rows = cursor.fetchall()

    tasks = []
    for row in rows:
        metadata = json.loads(row["metadata"]) if row["metadata"] else None
        tasks.append({
            "id": row["id"],
            "userId": row["user_id"],
            "channelId": row["channel_id"],
            "threadTs": row["thread_ts"],
            "taskDescription": row["task_description"],
            "cronExpression": row["cron_expression"],
            "scheduledTime": row["scheduled_time"],
            "status": row["status"],
            "createdAt": row["created_at"],
            "executedAt": row["executed_at"],
            "metadata": metadata
        })
    return tasks

def update_task_status(task_id: int, status: str) -> None:
    conn = get_connection()
    now = int(time.time())
    with _db_lock:
        if status in ("completed", "failed"):
            conn.execute(
                "UPDATE scheduled_tasks SET status = ?, executed_at = ? WHERE id = ?",
                (status, now, task_id)
            )
        else:
            conn.execute(
                "UPDATE scheduled_tasks SET status = ? WHERE id = ?",
                (status, task_id)
            )
        conn.commit()

def get_user_tasks(user_id: str) -> List[Dict[str, Any]]:
    conn = get_connection()
    with _db_lock:
        cursor = conn.execute(
            "SELECT * FROM scheduled_tasks WHERE user_id = ? ORDER BY created_at DESC LIMIT 20",
            (user_id,)
        )
        rows = cursor.fetchall()

    tasks = []
    for row in rows:
        metadata = json.loads(row["metadata"]) if row["metadata"] else None
        tasks.append({
            "id": row["id"],
            "userId": row["user_id"],
            "channelId": row["channel_id"],
            "threadTs": row["thread_ts"],
            "taskDescription": row["task_description"],
            "cronExpression": row["cron_expression"],
            "scheduledTime": row["scheduled_time"],
            "status": row["status"],
            "createdAt": row["created_at"],
            "executedAt": row["executed_at"],
            "metadata": metadata
        })
    return tasks

def cancel_task(task_id: int, user_id: str) -> bool:
    conn = get_connection()
    with _db_lock:
        cursor = conn.execute(
            "UPDATE scheduled_tasks SET status = 'cancelled' WHERE id = ? AND user_id = ? AND status = 'pending'",
            (task_id, user_id)
        )
        conn.commit()
        changes = cursor.rowcount
    return changes > 0

# ============================================
# DM Pairing Security
# ============================================

def generate_pairing_code(user_id: str) -> str:
    # Generate 6-character alphanumeric code
    code = "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
    expires_at = int(time.time()) + 3600  # 1 hour

    conn = get_connection()
    with _db_lock:
        # Delete existing codes
        conn.execute("DELETE FROM pairing_codes WHERE user_id = ?", (user_id,))
        # Insert new code
        conn.execute(
            "INSERT INTO pairing_codes (code, user_id, expires_at) VALUES (?, ?, ?)",
            (code, user_id, expires_at)
        )
        conn.commit()

    return code

def verify_pairing_code(code: str) -> Optional[str]:
    conn = get_connection()
    now = int(time.time())
    with _db_lock:
        cursor = conn.execute(
            "SELECT user_id FROM pairing_codes WHERE code = ? AND expires_at > ? AND approved = 0",
            (code.upper(), now)
        )
        row = cursor.fetchone()
    return row["user_id"] if row else None

def approve_pairing(code: str, approved_by: str) -> bool:
    user_id = verify_pairing_code(code)
    if not user_id:
        return False

    conn = get_connection()
    with _db_lock:
        conn.execute(
            "UPDATE pairing_codes SET approved = 1 WHERE code = ?",
            (code.upper(),)
        )
        conn.execute(
            "INSERT OR REPLACE INTO approved_users (user_id, approved_by) VALUES (?, ?)",
            (user_id, approved_by)
        )
        conn.commit()

    return True

def is_user_approved(user_id: str) -> bool:
    if "*" in config.security.allowed_users:
        return True
    if user_id in config.security.allowed_users:
        return True

    conn = get_connection()
    with _db_lock:
        cursor = conn.execute("SELECT 1 FROM approved_users WHERE user_id = ?", (user_id,))
        row = cursor.fetchone()
    return row is not None

# ============================================
# Cleanup and Maintenance
# ============================================

def cleanup_old_sessions(max_age_seconds: int = 86400 * 7) -> int:
    cutoff = int(time.time()) - max_age_seconds
    conn = get_connection()
    with _db_lock:
        cursor = conn.execute("DELETE FROM sessions WHERE last_activity < ?", (cutoff,))
        conn.commit()
        changes = cursor.rowcount
    logger.info(f"Cleaned up {changes} old sessions")
    return changes

def cleanup_expired_pairing_codes() -> int:
    now = int(time.time())
    conn = get_connection()
    with _db_lock:
        cursor = conn.execute("DELETE FROM pairing_codes WHERE expires_at < ? AND approved = 0", (now,))
        conn.commit()
        changes = cursor.rowcount
    return changes

def close_database() -> None:
    global _conn
    if _conn:
        with _db_lock:
            _conn.close()
            _conn = None
        logger.info("Database connection closed")
