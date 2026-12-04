-- =====================================================================
-- ParkSense | schema.sql
-- Step 1: database design (3 normalized tables) + seed data
-- Slots 1:N Sessions   |   Vehicles 1:N Sessions
-- =====================================================================
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS Slots (
    id      TEXT    PRIMARY KEY,                               -- e.g. 'A1', 'B9'
    level   INTEGER NOT NULL CHECK (level IN (1, 2)),
    type    TEXT    NOT NULL CHECK (type   IN ('Car', 'EV')),
    status  TEXT    NOT NULL DEFAULT 'free'
                    CHECK (status IN ('free', 'occupied'))
);

CREATE TABLE IF NOT EXISTS Vehicles (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    plate   TEXT    NOT NULL UNIQUE,
    type    TEXT    NOT NULL CHECK (type IN ('Car', 'EV'))
);

CREATE TABLE IF NOT EXISTS Sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slot_id     TEXT    NOT NULL REFERENCES Slots(id),
    vehicle_id  INTEGER NOT NULL REFERENCES Vehicles(id),
    entry       TEXT    NOT NULL,                              -- 'YYYY-MM-DD HH:MM:SS'
    "exit"      TEXT,                                          -- NULL = still parked
    fee         INTEGER                                        -- NULL until closed
);

-- Rule 3 enforced at DB level too: one open session per vehicle,
-- and one open session per slot.
CREATE UNIQUE INDEX IF NOT EXISTS ux_open_session_vehicle
    ON Sessions(vehicle_id) WHERE "exit" IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS ux_open_session_slot
    ON Sessions(slot_id)    WHERE "exit" IS NULL;

-- ---------------------------------------------------------------------
-- Seed A: 20 slots, all initially free
-- ---------------------------------------------------------------------
INSERT INTO Slots (id, level, type, status) VALUES
 ('A1',1,'Car','free'),('A2',1,'Car','free'),('A3',1,'Car','free'),('A4',1,'Car','free'),
 ('A5',1,'Car','free'),('A6',1,'Car','free'),('A7',1,'Car','free'),('A8',1,'Car','free'),
 ('A9',1,'EV','free'),('A10',1,'EV','free'),
 ('B1',2,'Car','free'),('B2',2,'Car','free'),('B3',2,'Car','free'),('B4',2,'Car','free'),
 ('B5',2,'Car','free'),('B6',2,'Car','free'),('B7',2,'Car','free'),('B8',2,'Car','free'),
 ('B9',2,'EV','free'),('B10',2,'EV','free');

-- ---------------------------------------------------------------------
-- Seed B: 3 pre-loaded vehicles with active sessions (entry times are
-- relative to first start-up so fees look realistic in the demo)
-- ---------------------------------------------------------------------
INSERT INTO Vehicles (plate, type) VALUES
 ('ABC 1234', 'Car'), ('XYZ 9876', 'Car'), ('KLM 4567', 'EV');

INSERT INTO Sessions (slot_id, vehicle_id, entry, "exit", fee) VALUES
 ('A1', (SELECT id FROM Vehicles WHERE plate = 'ABC 1234'), datetime('now','localtime','-135 minutes'), NULL, NULL),
 ('A2', (SELECT id FROM Vehicles WHERE plate = 'XYZ 9876'), datetime('now','localtime','-30 minutes'),  NULL, NULL),
 ('A9', (SELECT id FROM Vehicles WHERE plate = 'KLM 4567'), datetime('now','localtime','-250 minutes'), NULL, NULL);

UPDATE Slots SET status = 'occupied' WHERE id IN ('A1', 'A2', 'A9');
