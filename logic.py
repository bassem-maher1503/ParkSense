"""
ParkSense | logic.py  (Logic Tier)
----------------------------------
Domain classes (Slot, Vehicle, Session, FeePolicy), the business rules and the
`ParkingService` facade used by the UI. It never touches SQL directly: all
storage goes through database.py.

Business rules
  Rule 1  Nearest free slot matching the vehicle type (Car / EV)
  Rule 2  First hour 10, each additional hour 5, daily cap 60
  Rule 3  A plate cannot have two open sessions  -> ValidationError
"""
from __future__ import annotations

import csv
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import database as db

VEHICLE_TYPES = ("Car", "EV")
CURRENCY = "EGP"                       # change here to switch the currency label everywhere
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
_PLATE_RE = re.compile(r"^\w[\w \-]{1,14}$")


class ValidationError(Exception):
    """Raised when a business rule or input check is violated."""


# --------------------------------------------------------------------------
# Domain classes
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Slot:
    id: str
    level: int
    type: str
    status: str = "free"
    plate: Optional[str] = None        # plate currently parked here (if any)

    @property
    def is_free(self) -> bool:
        return self.status == "free"


@dataclass(frozen=True)
class Vehicle:
    plate: str
    type: str
    id: Optional[int] = None


@dataclass
class Session:
    id: int
    slot_id: str
    level: int
    plate: str
    vehicle_type: str
    entry: datetime
    exit: Optional[datetime] = None
    fee: Optional[int] = None

    @property
    def is_open(self) -> bool:
        return self.exit is None

    def duration(self, now: Optional[datetime] = None) -> timedelta:
        return (self.exit or now or datetime.now()) - self.entry

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Session":
        return cls(
            id=row["id"], slot_id=row["slot_id"], level=row["level"],
            plate=row["plate"], vehicle_type=row["vehicle_type"],
            entry=datetime.strptime(row["entry"], TIME_FORMAT),
            exit=datetime.strptime(row["exit_time"], TIME_FORMAT) if row["exit_time"] else None,
            fee=row["fee"],
        )


@dataclass(frozen=True)
class FeePolicy:
    """Rule 2: first hour 10, each additional (started) hour 5, cap 60 per 24 h."""
    first_hour: int = 10
    extra_hour: int = 5
    daily_cap: int = 60

    def calculate(self, entry: datetime, exit: datetime) -> int:
        seconds = int((exit - entry).total_seconds())
        if seconds < 0:
            raise ValidationError("Exit time cannot be earlier than entry time.")
        full_days, remainder = divmod(seconds, 24 * 3600)
        fee = full_days * self.daily_cap                 # every full 24 h costs the cap
        if remainder > 0 or full_days == 0:              # partial day (or a 0-minute stay)
            hours = max(1, -(-remainder // 3600))        # ceil: a started hour counts
            fee += min(self.first_hour + (hours - 1) * self.extra_hour, self.daily_cap)
        return fee


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def normalize_plate(plate: str) -> str:
    """'  abc   1234 ' -> 'ABC 1234'. Raises ValidationError if empty/invalid."""
    cleaned = re.sub(r"\s+", " ", (plate or "").strip()).upper()
    if not cleaned:
        raise ValidationError("Plate number is required.")
    if not _PLATE_RE.match(cleaned):
        raise ValidationError("Plate number must be 2-15 characters (letters, digits, space or dash).")
    return cleaned


def format_duration(td: timedelta) -> str:
    minutes = max(0, int(td.total_seconds() // 60))
    days, rem = divmod(minutes, 1440)
    hours, mins = divmod(rem, 60)
    parts = ([f"{days}d"] if days else []) + ([f"{hours}h"] if hours or days else []) + [f"{mins}m"]
    return " ".join(parts)


def _fmt(dt: datetime) -> str:
    return dt.strftime(TIME_FORMAT)


# --------------------------------------------------------------------------
# Service facade (what the UI calls)
# --------------------------------------------------------------------------
class ParkingService:
    def __init__(self, db_path: Path | str | None = None, policy: FeePolicy | None = None):
        self.db_path = db_path
        self.policy = policy or FeePolicy()
        db.init_db(db_path)

    # one short-lived connection per operation -> safe with Gradio's worker threads
    def _conn(self) -> sqlite3.Connection:
        return db.connect(self.db_path)

    # ---- UC1: Vehicle Entry ------------------------------------------------
    def enter_vehicle(self, plate: str, vehicle_type: str, now: Optional[datetime] = None) -> Session:
        plate = normalize_plate(plate)
        if vehicle_type not in VEHICLE_TYPES:
            raise ValidationError(f"Vehicle type must be one of: {', '.join(VEHICLE_TYPES)}.")
        now = now or datetime.now()
        conn = self._conn()
        try:
            with db.transaction(conn):
                open_one = db.get_open_session_by_plate(conn, plate)          # Rule 3
                if open_one:
                    raise ValidationError(
                        f"Vehicle {plate} is already inside the garage (slot {open_one['slot_id']})."
                    )
                slot = db.find_nearest_free_slot(conn, vehicle_type)           # Rule 1
                if slot is None:
                    raise ValidationError(f"No free {vehicle_type} slot is available right now.")
                vehicle_id = db.upsert_vehicle(conn, plate, vehicle_type)
                db.open_session(conn, vehicle_id, slot["id"], _fmt(now))
            return Session.from_row(db.get_open_session_by_plate(conn, plate))
        except sqlite3.IntegrityError as exc:                                  # DB safety net
            raise ValidationError(f"Could not register entry: {exc}") from exc
        finally:
            conn.close()

    # ---- UC2: Vehicle Exit & Payment --------------------------------------
    def _open_session_or_fail(self, conn, plate: str) -> Session:
        plate = normalize_plate(plate)
        row = db.get_open_session_by_plate(conn, plate)
        if row is None:
            raise ValidationError(f"Vehicle {plate} has no active parking session.")
        return Session.from_row(row)

    def preview_exit(self, plate: str, now: Optional[datetime] = None) -> tuple[Session, int]:
        """Fee the vehicle would pay right now (does not close the session)."""
        now = now or datetime.now()
        conn = self._conn()
        try:
            session = self._open_session_or_fail(conn, plate)
        finally:
            conn.close()
        return session, self.policy.calculate(session.entry, now)

    def exit_vehicle(self, plate: str, now: Optional[datetime] = None) -> Session:
        """Compute duration + fee, close the session, free the slot."""
        now = now or datetime.now()
        conn = self._conn()
        try:
            with db.transaction(conn):
                session = self._open_session_or_fail(conn, plate)
                fee = self.policy.calculate(session.entry, now)
                db.close_session(conn, session.id, _fmt(now), fee)
            session.exit, session.fee = now.replace(microsecond=0), fee
            return session
        finally:
            conn.close()

    # ---- UC3: Live Occupancy ----------------------------------------------
    def occupancy(self) -> list[dict]:
        """Free vs occupied per level, with a Car / EV split."""
        conn = self._conn()
        try:
            rows = db.occupancy_by_level(conn)
        finally:
            conn.close()
        levels: dict[int, dict] = {}
        for r in rows:
            lv = levels.setdefault(r["level"], {"level": r["level"], "total": 0, "free": 0, "occupied": 0})
            lv["total"] += r["total"]; lv["free"] += r["free"]; lv["occupied"] += r["occupied"]
            lv[r["type"]] = {"free": r["free"], "occupied": r["occupied"], "total": r["total"]}
        for lv in levels.values():
            lv["percent"] = round(100 * lv["occupied"] / lv["total"]) if lv["total"] else 0
        return [levels[k] for k in sorted(levels)]

    def slots(self) -> list[Slot]:
        conn = self._conn()
        try:
            return [Slot(r["id"], r["level"], r["type"], r["status"], r["plate"]) for r in db.list_slots(conn)]
        finally:
            conn.close()

    def active_sessions(self) -> list[Session]:
        conn = self._conn()
        try:
            return [Session.from_row(r) for r in db.list_active_sessions(conn)]
        finally:
            conn.close()

    def active_plates(self) -> list[str]:
        return [s.plate for s in self.active_sessions()]

    # ---- UC4: Export Report CSV -------------------------------------------
    def revenue_summary(self) -> dict:
        conn = self._conn()
        try:
            sessions = [Session.from_row(r) for r in db.list_all_sessions(conn)]
        finally:
            conn.close()
        done = [s for s in sessions if not s.is_open]
        by_level: dict[int, int] = {}
        for s in done:
            by_level[s.level] = by_level.get(s.level, 0) + (s.fee or 0)
        return {
            "total_revenue": sum(s.fee or 0 for s in done),
            "completed_sessions": len(done),
            "active_sessions": len(sessions) - len(done),
            "by_level": by_level,
        }

    def export_csv(self, path: Path | str | None = None) -> Path:
        """Write every session + a closing TOTAL REVENUE row to a CSV file."""
        conn = self._conn()
        try:
            sessions = [Session.from_row(r) for r in db.list_all_sessions(conn)]
        finally:
            conn.close()
        if path is None:
            folder = db.BASE_DIR / "exports"
            folder.mkdir(exist_ok=True)
            path = folder / f"parksense_report_{datetime.now():%Y%m%d_%H%M%S}.csv"
        path = Path(path)
        header = ["session_id", "plate", "vehicle_type", "level", "slot", "entry", "exit",
                  "duration_minutes", "fee", "status"]
        with path.open("w", newline="", encoding="utf-8-sig") as fh:   # utf-8-sig: opens cleanly in Excel
            w = csv.writer(fh)
            w.writerow(header)
            for s in sessions:
                w.writerow([
                    s.id, s.plate, s.vehicle_type, s.level, s.slot_id, _fmt(s.entry),
                    _fmt(s.exit) if s.exit else "",
                    int(s.duration().total_seconds() // 60) if s.exit else "",
                    s.fee if s.fee is not None else "",
                    "closed" if s.exit else "active",
                ])
            summary = self.revenue_summary()
            w.writerow(["TOTAL REVENUE", "", "", "", "", "", "", "", summary["total_revenue"],
                        f"{summary['completed_sessions']} closed"])
        return path
