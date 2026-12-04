# ParkSense: Smart Parking Garage

Automates vehicle entry, nearest-slot assignment, live occupancy tracking and fee calculation on exit.

**Architecture:** 3-tier modular Python | **Database:** SQLite | **UI:** Gradio

## Project structure

```
parksense/
├── schema.sql          Step 1  Tables (PK/FK), constraints, seed data
├── database.py         Data Tier   SQLite CRUD (free_slot, open_session, close_session, ...)
├── logic.py            Logic Tier  Slot, Vehicle, Session, FeePolicy, ValidationError, ParkingService
├── ui.py               UI Tier     Gradio web app (Entry, Exit & Payment, Live Occupancy, Reports)
├── test_console.py     Console tests (10 tests)
├── requirements.txt
├── exports/            CSV reports are saved here
└── docs/
    ├── diagrams/       Use Case, Activity, Sequence, DFD (Mermaid sources)
    └── DEMO_SCRIPT.md  2-minute live demo script
```

Dependencies only flow downward: `ui.py -> logic.py -> database.py`. The UI has no business rules and the database has no fee or validation logic.

## Run it

```bash
pip install -r requirements.txt
python test_console.py     # run the console tests first
python ui.py               # open http://127.0.0.1:7860
```

If `python ui.py` fails with `TypeError: get_logger() takes 1 positional argument...` (HTTP 500 on startup), run `pip install "opentelemetry-api<1.46"`. It is a version clash between fastapi and opentelemetry, not a bug in the project; `requirements.txt` already pins it.

`parksense.db` is created automatically from `schema.sql` on first run, with the 20 slots and the 3 pre-loaded vehicles (ABC 1234, XYZ 9876, KLM 4567). Delete the file to reset to the seed data.

## Use cases

| ID  | Use case | Where |
|-----|----------|-------|
| UC1 | Vehicle Entry | UI tab *Vehicle Entry* -> `ParkingService.enter_vehicle` |
| UC2 | Vehicle Exit & Payment | UI tab *Exit & Payment* -> `preview_exit` / `exit_vehicle` |
| UC3 | View Live Occupancy | UI tab *Live Occupancy* (auto-refreshes every 5 s) -> `occupancy`, `slots` |
| UC4 | Export Report CSV | UI tab *Reports* -> `export_csv` |

## Business rules

| Rule | Implementation |
|------|----------------|
| 1. Nearest free slot | `find_nearest_free_slot`: status `free`, same type, ordered by level then slot number (A1 < A2 < ... < A10 < B1 ...) |
| 2. Fee policy | `FeePolicy.calculate`: first hour 10, each additional started hour 5, cap 60 per 24 h |
| 3. No duplicate entry | `ValidationError` raised in `enter_vehicle`; also enforced by a partial unique index on open sessions |

Fee examples (all covered by tests):

| Parked | Fee |
|--------|-----|
| up to 1 h | 10 |
| 61 min | 15 |
| **3 h** | **20** |
| 10 h | 55 |
| 11 h or more (same day) | **60** (cap) |
| 25 h | 70 (a new 24 h block starts a new cap) |

The currency label is `CURRENCY = "EGP"` at the top of `logic.py`; change it there.

## Database schema

```
Slots(id PK, level, type, status)                    1 ---- N  Sessions
Vehicles(id PK, plate UNIQUE, type)                  1 ---- N  Sessions
Sessions(id PK, slot_id FK, vehicle_id FK, entry, exit NULL, fee)
```

A session with `exit IS NULL` is an active session. Plates are normalized (`" abc  1234 "` -> `ABC 1234`) before lookup.

## CSV report

`exports/parksense_report_<timestamp>.csv` has one row per session (plate, type, level, slot, entry, exit, duration in minutes, fee, status) and a final `TOTAL REVENUE` row. It opens directly in Excel.

## Diagrams

Mermaid sources in `docs/diagrams/`: `1_use_case`, `2_activity`, `3_sequence`, `4_dfd`. Render them on GitHub, in VS Code (Mermaid extension) or at mermaid.live, then export PNG/SVG for the final package.
