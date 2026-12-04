"""
ParkSense | database.py  (Data Tier)
------------------------------------
Relational SQLite storage and CRUD operations. This module knows NOTHING
about business rules (fees, validation messages): it only reads/writes rows.

Every function receives an open sqlite3.Connection, so the Logic Tier decides
when a group of operations forms one atomic transaction (see `transaction`).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "parksense.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"


# --------------------------------------------------------------------------
# Connection & setup
# --------------------------------------------------------------------------
def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a connection (autocommit mode; transactions are explicit)."""
    conn = sqlite3.connect(str(db_path or DEFAULT_DB_PATH), isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Atomic block: BEGIN IMMEDIATE locks writers, so two gates can't grab the same slot."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def init_db(db_path: Path | str | None = None) -> None:
    """Create tables and load seed data the first time the database is used."""
    conn = connect(db_path)
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Slots'"
        ).fetchone()
        if not exists:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    finally:
        conn.close()


def reset_db(db_path: Path | str | None = None) -> None:
    """Delete the database file and rebuild it from schema.sql (fresh seed data)."""
    path = Path(db_path or DEFAULT_DB_PATH)
    if path.exists():
        path.unlink()
    init_db(path)


# --------------------------------------------------------------------------
# Slots
# --------------------------------------------------------------------------
def find_nearest_free_slot(conn, vehicle_type: str) -> Optional[sqlite3.Row]:
    """Nearest = lowest level first, then lowest slot number (A1 < A2 < ... < A10)."""
    return conn.execute(
        """SELECT * FROM Slots
            WHERE status = 'free' AND type = ?
            ORDER BY level, CAST(SUBSTR(id, 2) AS INTEGER)
            LIMIT 1""",
        (vehicle_type,),
    ).fetchone()


def occupy_slot(conn, slot_id: str) -> None:
    conn.execute("UPDATE Slots SET status = 'occupied' WHERE id = ?", (slot_id,))


def free_slot(conn, slot_id: str) -> None:
    conn.execute("UPDATE Slots SET status = 'free' WHERE id = ?", (slot_id,))


def list_slots(conn) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT s.id, s.level, s.type, s.status, v.plate
             FROM Slots s
             LEFT JOIN Sessions x ON x.slot_id = s.id AND x."exit" IS NULL
             LEFT JOIN Vehicles v ON v.id = x.vehicle_id
            ORDER BY s.level, CAST(SUBSTR(s.id, 2) AS INTEGER)"""
    ).fetchall()


def occupancy_by_level(conn) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT level, type,
                  COUNT(*)                                       AS total,
                  SUM(CASE WHEN status = 'free'     THEN 1 ELSE 0 END) AS free,
                  SUM(CASE WHEN status = 'occupied' THEN 1 ELSE 0 END) AS occupied
             FROM Slots GROUP BY level, type ORDER BY level, type"""
    ).fetchall()


# --------------------------------------------------------------------------
# Vehicles
# --------------------------------------------------------------------------
def get_vehicle_by_plate(conn, plate: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM Vehicles WHERE plate = ?", (plate,)).fetchone()


def upsert_vehicle(conn, plate: str, vehicle_type: str) -> int:
    """Return the vehicle id, creating the row on first visit (updates type if it changed)."""
    row = get_vehicle_by_plate(conn, plate)
    if row is None:
        cur = conn.execute("INSERT INTO Vehicles (plate, type) VALUES (?, ?)", (plate, vehicle_type))
        return cur.lastrowid
    if row["type"] != vehicle_type:
        conn.execute("UPDATE Vehicles SET type = ? WHERE id = ?", (vehicle_type, row["id"]))
    return row["id"]


# --------------------------------------------------------------------------
# Sessions
# --------------------------------------------------------------------------
_SESSION_SELECT = """
    SELECT x.id, x.slot_id, x.vehicle_id, x.entry, x."exit" AS exit_time, x.fee,
           v.plate, v.type AS vehicle_type, s.level
      FROM Sessions x
      JOIN Vehicles v ON v.id = x.vehicle_id
      JOIN Slots    s ON s.id = x.slot_id
"""


def open_session(conn, vehicle_id: int, slot_id: str, entry: str) -> int:
    """Create an open session and mark its slot occupied."""
    cur = conn.execute(
        "INSERT INTO Sessions (slot_id, vehicle_id, entry) VALUES (?, ?, ?)",
        (slot_id, vehicle_id, entry),
    )
    occupy_slot(conn, slot_id)
    return cur.lastrowid


def close_session(conn, session_id: int, exit_time: str, fee: int) -> None:
    """Stamp exit time + fee, then free the slot the session was using."""
    row = conn.execute("SELECT slot_id FROM Sessions WHERE id = ? AND \"exit\" IS NULL", (session_id,)).fetchone()
    if row is None:
        raise LookupError(f"No open session with id {session_id}")
    conn.execute('UPDATE Sessions SET "exit" = ?, fee = ? WHERE id = ?', (exit_time, fee, session_id))
    free_slot(conn, row["slot_id"])


def get_open_session_by_plate(conn, plate: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        _SESSION_SELECT + ' WHERE v.plate = ? AND x."exit" IS NULL', (plate,)
    ).fetchone()


def list_active_sessions(conn) -> list[sqlite3.Row]:
    return conn.execute(_SESSION_SELECT + ' WHERE x."exit" IS NULL ORDER BY x.entry').fetchall()


def list_all_sessions(conn) -> list[sqlite3.Row]:
    return conn.execute(_SESSION_SELECT + " ORDER BY x.id").fetchall()
