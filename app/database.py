"""
SQLite Database Layer for TripSplit.

Uses WAL (Write-Ahead Logging) mode and busy timeouts so concurrent multi-user
requests never corrupt data or fail with spurious lock errors.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "tripsplit.db"


def get_db_path() -> Path:
    env_path = os.environ.get("DATABASE_PATH")
    path = Path(env_path) if env_path else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    conn = sqlite3.connect(str(path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=10000;")
    return conn


@contextmanager
def db_transaction(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager for atomic immediate write transactions."""
    conn = get_connection(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def db_readonly(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager for read-only queries."""
    conn = get_connection(db_path)
    try:
        yield conn
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    base_currency TEXT NOT NULL DEFAULT 'INR',
    join_code TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'active',       -- 'active' | 'closed'
    version INTEGER NOT NULL DEFAULT 1,          -- Optimistic concurrency version
    is_demo INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member',         -- 'admin' | 'member'
    joined_at TEXT NOT NULL,                     -- ISO timestamp or YYYY-MM-DDTHH:MM:SS
    left_at TEXT,                                -- NULL while active; ISO timestamp when left
    is_active INTEGER NOT NULL DEFAULT 1,
    avatar_color TEXT NOT NULL DEFAULT '#6366f1',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    position INTEGER NOT NULL,                   -- 0 = origin, N-1 = destination
    travel_mode_from_prev TEXT,                  -- NULL for pos 0; car|bus|train|flight|bike|walking
    arrival_at TEXT,
    departure_at TEXT,
    duration_hours REAL,
    notes TEXT DEFAULT '',
    lat REAL,
    lng REAL,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    amount_minor INTEGER NOT NULL,               -- Exact integer minor units (paise/cents)
    category TEXT NOT NULL,                      -- stay|food|transport|activities|shopping|other
    expense_date TEXT NOT NULL,                  -- YYYY-MM-DD
    paid_by INTEGER NOT NULL REFERENCES members(id) ON DELETE RESTRICT,
    split_type TEXT NOT NULL DEFAULT 'equal',    -- 'equal' | 'exact'
    is_fixed_cost INTEGER NOT NULL DEFAULT 0,    -- 1 for upfront/inherent fixed costs
    notes TEXT DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER REFERENCES members(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS expense_splits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    expense_id INTEGER NOT NULL REFERENCES expenses(id) ON DELETE CASCADE,
    member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
    share_minor INTEGER NOT NULL,                -- Exact integer minor units
    admin_override INTEGER NOT NULL DEFAULT 0,   -- 1 if included despite late-join/early-leave
    UNIQUE(expense_id, member_id)
);

CREATE TABLE IF NOT EXISTS settlement_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    from_member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
    to_member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
    amount_minor INTEGER NOT NULL,
    paid_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    actor_name TEXT NOT NULL,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_members_trip ON members(trip_id);
CREATE INDEX IF NOT EXISTS idx_stops_trip_pos ON stops(trip_id, position);
CREATE INDEX IF NOT EXISTS idx_expenses_trip_date ON expenses(trip_id, expense_date);
CREATE INDEX IF NOT EXISTS idx_splits_expense ON expense_splits(expense_id);
CREATE INDEX IF NOT EXISTS idx_activity_trip ON activity_logs(trip_id, id DESC);
"""


def init_db(db_path: Path | None = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()
