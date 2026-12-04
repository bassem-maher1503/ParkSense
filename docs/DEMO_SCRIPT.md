# ParkSense: 2-minute demo script

Start with a fresh database (`rm parksense.db`), then `python ui.py`. Keep the browser at 100% zoom.

| Time | Screen | Say / do |
|------|--------|----------|
| 0:00 - 0:15 | Live Occupancy | "ParkSense tracks a 20-slot, 2-level garage. Three vehicles are pre-loaded: Level 1 shows 3 occupied, 7 free." |
| 0:15 - 0:40 | Vehicle Entry | Enter `DEF 5555`, type Car, click *Register entry*. "The nearest free Car slot is assigned: A3." |
| 0:40 - 0:55 | Vehicle Entry | Enter `ABC 1234` again. "Rule 3: a plate can't have two open sessions, so the system rejects it." |
| 0:55 - 1:10 | Vehicle Entry | Enter `EV 7000`, type EV. "EV vehicles only get EV slots: A10." |
| 1:10 - 1:40 | Exit & Payment | Select `KLM 4567` (parked ~4 h), click *Preview fee*, then *Collect fee & close session*. "Parked about 4 h 10 m, so 5 started hours: 10 for the first plus 4 x 5 = 30." Then `ABC 1234` (about 2 h 15 m, 3 started hours) gives 20. Do this right after first launch, since the seeded entry times are relative to it. |
| 1:40 - 1:50 | Live Occupancy | "The slot is free again and the board updated." |
| 1:50 - 2:00 | Reports | Click *Export CSV report* and open the file. "Session logs and total revenue, ready for the manager." |

Closing line: "Three tiers (UI, Logic, Data), tested from the console for duplicate rejection, the 3-hour fee of 20 and the 60 daily cap."
