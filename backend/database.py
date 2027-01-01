"""PostgreSQL connection helpers for VeriTiga."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg import Connection
from psycopg.rows import dict_row

load_dotenv()

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Copy backend/.env.example to backend/.env and configure it."
        )
    return url


def connect_db() -> Connection:
    """Open a connection with dict rows and a UTC session timezone."""
    return psycopg.connect(_database_url(), row_factory=dict_row, options="-c timezone=UTC")


def get_db():
    """FastAPI dependency: one connection per request.

    Commits on success, rolls back on error, always closes.
    """
    conn = connect_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Apply schema.sql. Idempotent: safe to run on every startup."""
    with connect_db() as conn:
        conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
