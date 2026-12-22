"""Database access and schema migrations (PRAGMA user_version)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from . import allocations as alloc, claude, codex, paths, rates, work

LATEST = 2


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _baseline(conn: sqlite3.Connection) -> None:
    """Schema 1: the tables the tracker grew before versioning. Every statement is idempotent."""
    conn.execute("""CREATE TABLE IF NOT EXISTS requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at TEXT NOT NULL,
        session_id TEXT NOT NULL,
        turn_id TEXT NOT NULL,
        model TEXT NOT NULL,
        status TEXT NOT NULL,
        input_tokens INTEGER,
        cached_input_tokens INTEGER,
        output_tokens INTEGER,
        cache_write_input_tokens INTEGER,
        reasoning_output_tokens INTEGER,
        cwd TEXT
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS requests_turn_idx ON requests(session_id, turn_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS requests_at_idx ON requests(at)")
    conn.execute("""CREATE TABLE IF NOT EXISTS reports (
        session_id TEXT NOT NULL, turn_id TEXT NOT NULL,
        at TEXT NOT NULL, report TEXT NOT NULL,
        PRIMARY KEY (session_id, turn_id)
    )""")
    rates.migrate(conn)
    alloc.setup(conn)
    work.setup(conn)
    claude.setup(conn)


def _v2(conn: sqlite3.Connection) -> None:
    """Schema 2: bookkeeping for calls recovered from Codex session logs."""
    codex.setup(conn)


MIGRATIONS = {1: _baseline, 2: _v2}  # version -> function that upgrades from version-1


def version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _has_data(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name='requests'").fetchone() is not None


def backup_before_upgrade(path, old: int) -> None:
    """Copy the database through SQLite's backup API so a failed upgrade never loses history."""
    target_dir = paths.data_dir() / "backups"
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    src = sqlite3.connect(path)
    try:
        dst = sqlite3.connect(target_dir / f"usage-v{old}-{stamp}.sqlite3")
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def connect() -> sqlite3.Connection:
    path = paths.data_dir() / "usage.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=20)
    conn.execute("PRAGMA busy_timeout = 20000")
    current = version(conn)
    if current > LATEST:
        conn.close()
        raise RuntimeError(f"Baza ma schemat {current}, a ta wersja aitrack zna {LATEST}. Zaktualizuj aitrack.")
    if current < LATEST:
        if current > 0 or _has_data(conn):
            conn.close()
            backup_before_upgrade(path, current)
            conn = sqlite3.connect(path, timeout=20)
            conn.execute("PRAGMA busy_timeout = 20000")
        for target in range(current + 1, LATEST + 1):
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                if version(conn) >= target:  # another process finished the upgrade first
                    continue
                MIGRATIONS[target](conn)
                conn.execute(f"PRAGMA user_version = {target}")
        rates.sync_catalog(conn)
    return conn
