#!/usr/bin/env python3
"""flightbot/storage.py — SQLite persistence layer (stdlib sqlite3).

Database: flightbot.db (in the repository directory).
Connections are opened per operation and closed (short transactions).
No secret values ever end up here (chat_id is a data key, not a login secret).
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "flightbot.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL,
    departure TEXT NOT NULL,
    arrival TEXT NOT NULL,
    threshold_pln REAL,
    baseline_pln REAL,
    last_notified_price REAL,
    last_notified_at TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    departure TEXT NOT NULL,
    arrival TEXT NOT NULL,
    flight_date TEXT,
    price_pln REAL,
    fetched_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


@contextmanager
def _db():
    """Short connection: commit on success, always close."""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with _db() as conn:
        conn.executescript(SCHEMA)


def add_alert(chat_id: str, departure: str, arrival: str,
              threshold_pln: float | None = None,
              baseline_pln: float | None = None) -> int:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO alerts (chat_id, departure, arrival, threshold_pln, baseline_pln) "
            "VALUES (?, ?, ?, ?, ?)",
            (str(chat_id), departure, arrival, threshold_pln, baseline_pln),
        )
        return cur.lastrowid


def list_alerts(chat_id: str | None = None, active_only: bool = True) -> list[sqlite3.Row]:
    """chat_id=None -> alerts of ALL chats (monitoring loop)."""
    q = "SELECT * FROM alerts"
    clauses: list[str] = []
    params: list[str] = []
    if chat_id is not None:
        clauses.append("chat_id = ?")
        params.append(str(chat_id))
    if active_only:
        clauses.append("active = 1")
    if clauses:
        q += " WHERE " + " AND ".join(clauses)
    q += " ORDER BY id"
    with _db() as conn:
        return conn.execute(q, params).fetchall()


def deactivate_alert(alert_id: int, chat_id: str) -> bool:
    with _db() as conn:
        cur = conn.execute(
            "UPDATE alerts SET active = 0 WHERE id = ? AND chat_id = ?",
            (int(alert_id), str(chat_id)),
        )
        return cur.rowcount > 0


def update_alert_state(alert_id: int, **fields) -> None:
    """Updates selected alert columns, e.g. last_notified_price,
    last_notified_at, baseline_pln."""
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with _db() as conn:
        conn.execute(f"UPDATE alerts SET {cols} WHERE id = ?",
                     (*fields.values(), int(alert_id)))


def add_history(departure: str, arrival: str, flight_date: str,
                price_pln: float) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO price_history (departure, arrival, flight_date, price_pln) "
            "VALUES (?, ?, ?, ?)",
            (departure, arrival, flight_date, price_pln),
        )
