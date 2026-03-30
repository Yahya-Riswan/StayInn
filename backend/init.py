import logging
from database import get_db
from auth import ensure_admin_exists

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ZahiHost.Init")

def init_database():
    """Creates the required internal tables for ZahiHost auth and permissions."""
    conn = get_db()
    try:
        logger.info("Initializing database schemas...")

        # 1. Create _users table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS _users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT DEFAULT 'user',
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 2. Create _permissions table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS _permissions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                collection TEXT NOT NULL,
                can_read INTEGER DEFAULT 0,
                can_write INTEGER DEFAULT 0,
                can_delete INTEGER DEFAULT 0,
                FOREIGN KEY(user_id) REFERENCES _users(id) ON DELETE CASCADE
            )
        """)

        # 3. Create _api_keys table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS _api_keys (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                key_hash TEXT NOT NULL,
                user_id TEXT,
                scopes TEXT,
                is_active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_used TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES _users(id) ON DELETE CASCADE
            )
        """)

        conn.commit()
        logger.info("Core tables (_users, _permissions, _api_keys) created successfully.")

    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    # 1. Create the tables
    init_database()
    
    # 2. Create the default admin account (using the function already in your auth.py)
    ensure_admin_exists()
    
    print("\n✅ Database initialized! You can now run main.py")