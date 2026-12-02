"""Database helpers for MediTrack (built-in sqlite3 only)."""
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "meditrack.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"


def get_db(db_path=None):
    """Read-write connection with foreign keys on and dict-like rows."""
    conn = sqlite3.connect(str(db_path or DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_readonly_db(db_path=None):
    """Read-only connection for the SQL console and db_shell.

    Opened with mode=ro at the file level, plus PRAGMA query_only as a
    second guard, so any INSERT/UPDATE/DELETE/DROP fails.
    """
    path = Path(db_path or DB_PATH).resolve()
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA query_only = ON")
    return conn


def init_db(db_path=None):
    """Create all tables, indexes, triggers and views from schema.sql."""
    conn = get_db(db_path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


def reset_db(db_path=None):
    """Delete the database file, recreate the schema and load demo data."""
    path = Path(db_path or DB_PATH)
    if path.exists():
        path.unlink()
    init_db(path)
    import seed  # imported here to avoid a circular import (seed uses db)
    seed.seed(path)
