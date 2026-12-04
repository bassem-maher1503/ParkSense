"""
ParkSense | test_console.py
---------------------------
Console tests for the Data + Logic tiers (no UI needed).
Run:  python test_console.py        (or: pytest test_console.py)

Verifies: duplicate-plate rejection, 3-hour fee = 20, 60 daily cap,
nearest-slot assignment, slot freeing on exit, full garage, CSV export.
"""
import csv
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from logic import FeePolicy, ParkingService, ValidationError, normalize_plate

T0 = datetime(2026, 1, 1, 8, 0, 0)


def new_service() -> ParkingService:
    tmp = Path(tempfile.mkdtemp()) / "test.db"
    return ParkingService(tmp)


def expect_error(fn, *args, contains: str = ""):
    try:
        fn(*args)
    except ValidationError as exc:
        assert contains.lower() in str(exc).lower(), f"unexpected message: {exc}"
        return
    raise AssertionError("ValidationError was not raised")


def test_seed_data():
    svc = new_service()
    slots = svc.slots()
    assert len(slots) == 20
    assert sum(1 for s in slots if s.type == "EV") == 4
    assert sorted(svc.active_plates()) == ["ABC 1234", "KLM 4567", "XYZ 9876"]
    occ = svc.occupancy()
    assert [lv["level"] for lv in occ] == [1, 2]
    assert occ[0]["occupied"] == 3 and occ[0]["free"] == 7
    assert occ[1]["occupied"] == 0 and occ[1]["free"] == 10


def test_nearest_slot_rule():
    svc = new_service()
    assert svc.enter_vehicle("CAR 0001", "Car", T0).slot_id == "A3"      # A1, A2 taken
    assert svc.enter_vehicle("EV 0001", "EV", T0).slot_id == "A10"       # A9 taken
    assert svc.enter_vehicle("EV 0002", "EV", T0).slot_id == "B9"        # level 1 EV full
    assert svc.enter_vehicle("EV 0003", "EV", T0).slot_id == "B10"
    expect_error(svc.enter_vehicle, "EV 0004", "EV", T0, contains="No free EV")


def test_duplicate_entry_rejected():
    svc = new_service()
    expect_error(svc.enter_vehicle, "ABC 1234", "Car", T0, contains="already inside")
    expect_error(svc.enter_vehicle, "  abc   1234 ", "Car", T0, contains="already inside")  # normalised
    svc.enter_vehicle("NEW 1111", "Car", T0)
    expect_error(svc.enter_vehicle, "NEW 1111", "Car", T0, contains="already inside")


def test_fee_policy():
    p = FeePolicy()
    f = lambda minutes: p.calculate(T0, T0 + timedelta(minutes=minutes))
    assert f(0) == 10            # minimum: first hour
    assert f(60) == 10
    assert f(61) == 15           # a started hour counts
    assert f(180) == 20          # 3 hours  -> 10 + 5 + 5
    assert f(10 * 60) == 55
    assert f(11 * 60) == 60      # cap reached
    assert f(12 * 60) == 60      # daily cap holds
    assert f(24 * 60) == 60
    assert f(25 * 60) == 70      # next day starts a new cap window: 60 + 10
    assert f(48 * 60) == 120
    expect_error(p.calculate, T0, T0 - timedelta(minutes=1), contains="earlier")


def test_exit_flow_frees_slot():
    svc = new_service()
    s = svc.enter_vehicle("FLOW 100", "Car", T0)
    assert s.slot_id == "A3"
    _, preview = svc.preview_exit("FLOW 100", T0 + timedelta(hours=3))
    assert preview == 20 and "FLOW 100" in svc.active_plates()           # preview doesn't close
    closed = svc.exit_vehicle("FLOW 100", T0 + timedelta(hours=3))
    assert closed.fee == 20 and closed.exit is not None
    assert "FLOW 100" not in svc.active_plates()
    assert next(x for x in svc.slots() if x.id == "A3").is_free
    assert svc.enter_vehicle("FLOW 100", "Car", T0 + timedelta(hours=4)).slot_id == "A3"  # can return


def test_daily_cap_on_exit():
    svc = new_service()
    svc.enter_vehicle("CAP 5000", "Car", T0)
    assert svc.exit_vehicle("CAP 5000", T0 + timedelta(hours=12)).fee == 60


def test_exit_unknown_or_already_exited():
    svc = new_service()
    expect_error(svc.exit_vehicle, "NOPE 000", contains="no active")
    svc.enter_vehicle("ONCE 111", "Car", T0)
    svc.exit_vehicle("ONCE 111", T0 + timedelta(hours=1))
    expect_error(svc.exit_vehicle, "ONCE 111", contains="no active")


def test_garage_full_and_type_matching():
    svc = new_service()
    for i in range(14):                                                  # 16 car slots - 2 seeded
        svc.enter_vehicle(f"FILL {i:03d}", "Car", T0)
    expect_error(svc.enter_vehicle, "LATE 999", "Car", T0, contains="No free Car")
    assert svc.enter_vehicle("EVX 0001", "EV", T0).slot_id == "A10"      # EV slots untouched by cars


def test_input_validation():
    svc = new_service()
    expect_error(svc.enter_vehicle, "", "Car", T0, contains="required")
    expect_error(svc.enter_vehicle, "A", "Car", T0, contains="2-15")
    expect_error(svc.enter_vehicle, "OK 1234", "Truck", T0, contains="Car, EV")
    assert normalize_plate(" xyz   9876 ") == "XYZ 9876"


def test_csv_export():
    svc = new_service()
    svc.enter_vehicle("CSV 0001", "Car", T0)
    svc.exit_vehicle("CSV 0001", T0 + timedelta(hours=3))
    path = svc.export_csv(Path(tempfile.mkdtemp()) / "report.csv")
    rows = list(csv.reader(path.open(encoding="utf-8-sig")))
    assert rows[0][:3] == ["session_id", "plate", "vehicle_type"]
    assert len(rows) == 1 + 4 + 1                                        # header + 3 seeded + 1 new + TOTAL
    csv_row = next(r for r in rows if r[1] == "CSV 0001")
    assert csv_row[8] == "20" and csv_row[9] == "closed" and csv_row[7] == "180"
    assert rows[-1][0] == "TOTAL REVENUE" and rows[-1][8] == "20"
    assert svc.revenue_summary()["total_revenue"] == 20


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except Exception as exc:                                         # noqa: BLE001
            failed += 1
            print(f"  FAIL  {name}: {exc!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed")
    raise SystemExit(1 if failed else 0)
