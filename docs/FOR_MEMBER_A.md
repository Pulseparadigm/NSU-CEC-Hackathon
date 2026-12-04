# For Member A: things to fix or confirm (from Member B's edge-case tests)

Member B ran ~130 edge-case tests plus 40 random mixtures (`tests/test_edge_cases.py`) against the shared pipeline.
Eight bugs in Member B's code were fixed. The items below are in Member A's code. None breaks the demo data,
but each can break on odd input.

## 1. Role 2 (`app/roles/hydraulic.py`) crashes on a NULL `pressure_kpa`
A pressure event whose `pressure_kpa` is NULL makes Role 2 throw, and the whole role goes down.
**Fix:** skip such rows (treat as "no reading"). Real feeds have gaps.
Test: `tests/test_edge_cases.py` (marked `xfail(strict=True)`; it will fail loudly once fixed, then remove the marker).

## 2. Role 1 (`app/roles/temporal.py`) uses rows dated after the data clock
A metric row with `ts > as_of` still influences today's decision, so a replay at 10:00 can use data from 14:00.
**Fix:** ignore rows with `ts > as_of`.
Test: `tests/test_edge_cases.py` (`xfail(strict=True)`; remove the marker after the fix).

## 3. Question: what does `field_crew` mean in `app/ingest/simulate.py` `EXPECTED`?
The code does not define it. Member B's tuning (`app/fusion/tuning.py`, `judge()`) reads it as:
- `field_crew: True`  = a crew should be sent to look for a leak (acoustic survey suggested AND actionable)
- `field_crew: False` = no such crew (billing artifact, demand surge, report flood where we verify first, quiet day)

**Please confirm or correct.** A wrong reading would change Member B's accuracy numbers (`docs/TUNING_REPORT.md`).

## 4. Optional: `SIM-0018`
A small demand surge was missed by Role 1 in the simulated cases. Worth a look if there is time.

Reply in chat or edit this file; Member B will update the tests and the tuning report accordingly.
