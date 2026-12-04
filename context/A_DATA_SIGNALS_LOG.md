# Member A - Data and signals: work log

Owner: Rifa (branch `a/data-signals`). Plan: `docs/TEAM_PLAN.md`, column "Member A".
Newest entries at the top. Claude updates this file as work happens.

## Task list
| Time | Task | Status |
|---|---|---|
| 0:45-1:30 | Ingest 8 baseline files, validate against schemas, reject + log `invalid_ingest.csv` | DONE (not committed yet) |
| 1:30-2:15 | History generator: 28 days per DMA, `source=generated` | next |
| 2:15-3:00 | Role 1 temporal (night-flow z-score + CUSUM, apparent loss, billing-artifact, demand-surge) | todo |
| 3:00-3:45 | Role 2 hydraulic (pressure events, sensor freshness, WO age/SLA), scenario C overlay | todo |
| 3:45-4:30 | Scenario replay A-E (CLI/API) | todo |
| 4:30-5:30 | Tests incl. holdout self-test | todo (ingest tests done) |
| 5:30-6:15 | `docs/DATA_NOTE.md` | todo |

## Where the code runs (for now)
- Everything runs **locally** with the project's Python in `.venv/` (Python 3.13). No server and no Docker yet: the web app (FastAPI + UI) and Docker setup are Member C's part.
- Member A's code is a library + command-line step: `.venv/bin/python -m app.ingest` builds the SQLite file `data/neurahack.db` (gitignored). Later B's roles and C's API read that file.
- Tests: `.venv/bin/pytest -q tests`. On Windows use `.venv\Scripts\python` instead of `.venv/bin/python`.
- To look inside the DB: VS Code extension "SQLite Viewer", or `sqlite3 data/neurahack.db`.

## Log

### 2026-12-04 - DB built locally
- Ran `python -m app.ingest`: `data/neurahack.db` created (8 baseline files loaded, 6 rejects logged).

### 2026-12-04 - Task 1: ingest layer
**What was built**
- `app/ingest/paths.py` - where data and DB live. Env vars `DATA_DIR` (default `Data_Pack/`) and `DB_PATH` (default `data/neurahack.db`). Works on Windows/macOS/Linux.
- `app/ingest/validate.py` - checks one row:
  1. converts CSV text to the type the schema wants (numbers, integers, UTC timestamps, `ok|stale` -> list of flags, empty or `null` -> missing);
  2. runs the JSON schema (required fields, allowed values, minimum 0, ID pattern);
  3. checks the `dma_id` exists in `dma_master`.
  Returns the clean row, or a list of reasons. Nothing is silently fixed.
- `app/ingest/db.py` - SQLite tables. Every data row has `source` (original / generated / scenario_x / api). Flags stored as `ok` or `stale|estimated`. `observed_at` column keeps the real measurement time (needed for scenario C stale rows).
- `app/ingest/loader.py` - `ingest_rows()`, `ingest_csv()`, `load_baseline()`. Good rows are inserted; bad rows go to `ingest_rejects` with the raw row and reasons; every load writes a line to `ingest_log`. Duplicate rows are rejected, not overwritten. DMA polygons from the geojson are attached to `dma_master`.
- `python -m app.ingest` - wipes and rebuilds the DB from the baseline, prints a summary.
- `tests/test_ingest.py` - 9 tests, all passing (`.venv/bin/pytest -q tests`).

**Result**
- 8 baseline files load with 0 rejects: dma_master 8, dma_metrics 17, citizen_reports 5, work_orders 4, pressure_events 3, critical_sites 5, crews 5, landmark_gazetteer 8.
- `invalid_ingest.csv`: 6 of 6 rejected, one reason each:
  1. negative consumption (below minimum 0)
  2. `not-a-timestamp` is not a valid UTC timestamp
  3. unknown DMA `DMA-XXX-999`
  4. `unknown_flag` is not an allowed flag
  5. `abc` is not a number
  6. `dma_id` is empty

**Decisions**
- `ground_truth_tag` is NOT stored with the metrics. It goes to a separate `validation_labels` table, so roles and fusion cannot use it by mistake (the rules say it is for offline checking only).
- Work orders with assignee `null` are stored as real NULL (unassigned): WO-9100, WO-9155.
- Timestamps are stored as UTC text `2025-12-01T00:00:00Z`; a timestamp with no timezone is rejected.

**Open points**
- The team has not agreed the shared contracts yet (`app/contracts.py`, table list). The tables in `app/ingest/db.py` are my proposal - show B and C before they build on them.
- Not committed or pushed yet.
