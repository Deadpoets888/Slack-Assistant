import os
import sys
import sqlite3

# Resolve local paths to allow importing app modules if needed
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

DATABASE_PATH = os.getenv("DATABASE_PATH") or "./data/assistant.db"

def main():
    print("[Database Setup] Slack AI Assistant - Database Setup (Python)\n")

    if os.path.exists(DATABASE_PATH):
        try:
            answer = input(f"Database already exists at {DATABASE_PATH}.\nDo you want to reset it? (y/N): ")
        except (KeyboardInterrupt, EOFError):
            print("\nSetup cancelled.")
            sys.exit(0)

        if answer.lower() != "y":
            print("Setup cancelled.")
            sys.exit(0)

        print("Removing existing database...")
        try:
            os.remove(DATABASE_PATH)
            # Remove WAL files if present
            for ext in ("-wal", "-shm"):
                if os.path.exists(DATABASE_PATH + ext):
                    os.remove(DATABASE_PATH + ext)
        except Exception as e:
            print(f"Error removing database: {e}")
            sys.exit(1)

    db_dir = os.path.dirname(DATABASE_PATH)
    if db_dir and not os.path.exists(db_dir):
        print(f"Creating directory: {db_dir}")
        os.makedirs(db_dir, exist_ok=True)

    print(f"Creating database: {DATABASE_PATH}")
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
    except Exception as e:
        print(f"Failed to connect to database: {e}")
        sys.exit(1)

    print("Creating schema...")
    try:
        conn.executescript("""
            -- Sessions table
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                channel_id TEXT,
                thread_ts TEXT,
                session_type TEXT NOT NULL DEFAULT 'dm',
                created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                last_activity INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                metadata TEXT
            );

            -- Messages table
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                slack_ts TEXT,
                thread_ts TEXT,
                created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                metadata TEXT,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
            );

            -- Scheduled tasks table
            CREATE TABLE scheduled_tasks (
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
            );

            -- Pairing codes table
            CREATE TABLE pairing_codes (
                code TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                expires_at INTEGER NOT NULL,
                approved INTEGER NOT NULL DEFAULT 0
            );

            -- Approved users table
            CREATE TABLE approved_users (
                user_id TEXT PRIMARY KEY,
                approved_at INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
                approved_by TEXT
            );

            -- Indexes
            CREATE INDEX idx_messages_session ON messages(session_id);
            CREATE INDEX idx_messages_created ON messages(created_at);
            CREATE INDEX idx_sessions_user ON sessions(user_id);
            CREATE INDEX idx_sessions_channel ON sessions(channel_id);
            CREATE INDEX idx_scheduled_tasks_status ON scheduled_tasks(status);
            CREATE INDEX idx_pairing_codes_user ON pairing_codes(user_id);
        """)
        conn.commit()
        print("Schema created successfully!\n")
    except Exception as e:
        print(f"Failed to create schema: {e}")
        conn.close()
        sys.exit(1)

    print("Tables created:")
    try:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        tables = cursor.fetchall()
        for t in tables:
            t_name = t["name"]
            c_cursor = conn.execute(f"SELECT COUNT(*) as count FROM {t_name}")
            count = c_cursor.fetchone()["count"]
            print(f"  - {t_name} ({count} rows)")
    except Exception as e:
        print(f"Failed to inspect tables: {e}")

    conn.close()
    print("\nDatabase setup complete!")
    print(f"Database location: {DATABASE_PATH}")

if __name__ == "__main__":
    main()
