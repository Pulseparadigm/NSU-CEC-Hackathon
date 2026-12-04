> **STATUS (2026-12-04): superseded.** The team unified on ONE database layout, but it is the one defined in `app/db.py` (Member C), with Member A's compatibility views (`citizen_reports`, `landmark_gazetteer`) and a `data_clock` view for B's code; see the section "One database, one ingest path, one fusion" in `docs/ARCHITECTURE.md` on branch `c/db-unify`. That is Option 2 in the list below (the user had chosen Option 1). The reasoning and the two findings that follow are kept for the record.

# One database layout for the whole system - plan (decision: Option 1)

**Decision (Member B, 2026-12-04): Member A's layout is the system of record.** The ingest layer (`app/ingest`) owns the
data tables. Member C's API opens that same database and adds only her own tables (cases, audit log, rank snapshot).
Owners: **C** does most of the work (about 1-1.5 h), **A** about 15 min, **B** about 20 min.

## Why we must do this (evidence, measured on the merged branch)
1. **The API crashes when A and C are merged.** C's `app/api/pipeline.py` finds A's `app.ingest.load_baseline` by name and
   runs it on C's tables. A's loader writes to `ingest_log`, which does not exist in C's layout:
   `sqlite3.OperationalError: no such table: ingest_log`. Result: **20 of 23 API tests error at startup**. (The function
   signatures of `load_baseline` and `ingest_rows` already match the contract; the table layout does not.)
2. **C's own baseline load has no generated history.** C's database has 4 rows per DMA for 3 DMAs and 1 row for the rest;
   A's has 28 per DMA. Role 1 cannot build a baseline from that. Measured through C's API with B's fusion: GUL-014 (the real
   leak) shows "report cluster, unverified" with confidence 0.45 at rank 2, and JTR-002 / DHN-003 show "insufficient data".
   With A's history the same fusion ranks GUL-014 and MDP-007 first as suspected physical loss.

Both problems disappear when there is **one** data layout. Everything below keeps C's cases, audit, UI, observability,
Docker and load test unchanged.

## Name map: C's layout -> A's layout
| C (old) | A (new, system of record) | Note |
|---|---|---|
| `reports` | `citizen_reports` | no `resolved_dma_id` / `review_flag`; use B's helper `role3.resolved_reports(conn)` |
| `landmarks` | `landmark_gazetteer` | only B's role reads it |
| `dma_boundaries.geojson` | `dma_master.boundary_geojson` | geometry JSON |
| `app_state` | `data_clock` | same key/value use; A's `get_state` / `set_state` |
| `sensor_status.updated_as_of` | `sensor_status.as_of` | |
| `ingest_rejects(ts, source, reason, raw)` | `ingest_rejects(rejected_at, source_file, reasons_json, raw_json)` | map for the API response |
| `dma_metrics.ground_truth_tag` | table `validation_labels` | never read by roles or fusion |
| `cases`, `audit_log`, `rank_snapshot` | **unchanged, C-owned** | created next to A's tables |
Tables with the same name and compatible columns: `dma_master`, `dma_metrics`, `work_orders`, `pressure_events`,
`critical_sites`, `crews`.

## Member C - steps (in this order)
**0. Get A's and B's code into your branch.** Branch `b/reports-cleaning` contains A (ingest, Roles 1-2) and B (Role 3, Role 4, fusion, adapter). Merge it into `c/app-ops` (`git merge origin/b/reports-cleaning`). Expected small conflicts: `.gitignore`, `app/__init__.py` (keep yours, it has `APP_VERSION`), `tests/conftest.py` (keep yours), and the two `context/` notes (keep both sides). Until steps 1-2 are done, about 20 API tests will error: that is the problem this plan fixes. Then create your working branch `c/db-unify` from the result.

**1. `app/db.py`: keep only C's tables and use A's connection.**
```python
from app.ingest.db import connect as _ingest_connect, get_state, set_state, reset as _ingest_reset   # A's layout
from app.ingest.scenarios import get_as_of, advance_clock
C_ONLY_SCHEMA = """ ...the CREATE TABLE statements for cases, audit_log, rank_snapshot only... """

def connect(path):
    conn = _ingest_connect(path)            # creates A's tables, row_factory=sqlite3.Row
    conn.executescript(C_ONLY_SCHEMA)
    return conn

def reset_all(conn):
    _ingest_reset(conn)                     # only clears A's data tables
    for t in ("cases", "audit_log", "rank_snapshot"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
```
Keep `data_version()` / `bump_data_version()` but store the counter with A's `set_state(conn, "data_version", ...)`
(table `data_clock`). Delete the old `SCHEMA` copies of A's tables and `app_state`.

**2. `app/api/pipeline.py` (lines ~28-82): call A directly, no more lookup by name.**
```python
from app.ingest import rebuild, ingest_rows as a_ingest_rows, replay as a_replay

def _report(d, kind, source="original"):          # A's dict / IngestResult.as_dict() -> your IngestReport
    return IngestReport(kind=kind, source=source, accepted=d["accepted"], rejected=d["rejected"],
        rejects=[RejectRow(row_number=r["row_number"], reason="; ".join(r["reasons"]), raw=r["raw"]) for r in d["rejects"]])

def load_baseline(conn, data_dir):
    s = rebuild(conn, history=True)                # baseline files + 28-day generated history + data clock, one call
    bump_data_version(conn)
    return [_report(v, v["kind"]) for v in s["baseline"].values()]

def ingest_rows(conn, data_dir, kind, rows, source):
    res = a_ingest_rows(conn, kind, rows, source).as_dict()
    bump_data_version(conn)
    return _report(res, kind, source)

def replay_scenario(conn, data_dir, scenario_id):
    r = a_replay(conn, scenario_id)                # {'scenario','title','steps':{file:{accepted,rejected,rejects}},'as_of'}
    bump_data_version(conn)
    return [_report({**st, "kind": f"scenario_{scenario_id}"}, f"scenario_{scenario_id}") for st in r["steps"].values()]
```
Scenarios replay in order **A, B, C, D, E** on one database; `rebuild(conn)` wipes first, so use it only at startup/reset.

**3. Delete `app/api/fallback_ingest.py`** and every call to it (one ingest path only).

**4. Table-name edits in your other files** (all line numbers from the merged tree):
| File : line | Change |
|---|---|
| `app/api/main.py:217` | `SELECT dma_id, boundary_geojson AS geojson FROM dma_master WHERE boundary_geojson IS NOT NULL` |
| `app/api/main.py:241` | use `role3.resolved_reports(conn)` filtered by `resolved_dma_id` (replaces `FROM reports WHERE resolved_dma_id=?`) |
| `app/api/main.py:261` | same helper, keep rows with `review_flag == 1` (unresolved reports) |
| `app/api/main.py:323` | `ingest_rejects`: select `id, kind, source_file, row_number, raw_json, reasons_json, rejected_at` and map to your response shape |
| `app/api/fallback_ranker.py:203, 227` | `FROM citizen_reports` and use `role3.resolved_reports(conn)` (or `dma_id_hint` only) instead of `resolved_dma_id` / `review_flag` |
| `app/api/fallback_ranker.py:152`, `app/api/main.py:244` | `sensor_status` still works; the column is `as_of` (was `updated_as_of`) |
| any `get_state` of `app_state` | now `data_clock` through A's `get_state` |
`from app.roles.reports import role3` gives `resolved_reports(conn)` -> list of dicts with `resolved_dma_id`, `review_flag`,
`review_reason`, `map_method`, `map_confidence`, `language` (B delivered it).

**5. `rank_snapshot` stays yours.** You keep writing it after every queue build. B will read it back for the frozen rank
(see B's step 2).

**6. Tests and checks (C's definition of done).**
- `python -m pytest -q` is green: the 23 API tests plus A's and B's tests (about 236 in total).
- `GET /version` reports `ingest: app.ingest` and `fusion: app.fusion`.
- `GET /queue` right after startup: GUL-014 rank 1 and MDP-007 rank 2, both "suspected physical loss", `ranker: fusion`.
- Replay scenarios through the API: B -> DHN-003 `report_cluster_unverified` with `review_required`; C -> GUL stale (confidence at most 0.6, frozen at 14:32), MDP-007 offline (at most 0.35, 10:05); E -> GUL-014 closed, linked case closed.
- Cases and audit rows survive a scenario replay; `docker compose up --build` still serves `/health`.
- Re-run the load test once (the queue now runs A's and B's roles: measured about 48 ms warm, about 0.5 s on the first call; your queue cache hides it).

## Member A - steps (about 15 min)
1. **Do not rename** these (C and B import them): `app.ingest.connect`, `reset`, `rebuild`, `load_baseline`, `ingest_rows`,
   `replay`, `get_state`, `set_state`, `scenarios.get_as_of`, `scenarios.advance_clock`.
2. Confirm `reset()` clears only A's data tables (it does today: `DATA_TABLES`), so C's `cases` and `audit_log` are not wiped.
3. Optional, saves C code: add `IngestResult.as_report()` returning `{kind, source, accepted, rejected, rejects:[{row_number, reason, raw}], notes}`.
4. Tell C if `replay()` is not safe to call twice for the same scenario (it has a `force` flag).

## Member B - steps (about 20 min, after C's step 1-2)
1. Done: `role3.resolved_reports(conn)` and the scenario B text (`10 reports -> 6 unique messages -> 3 kinds of complaint
   -> 1 supply issue`, plus 1 unclear report) shown on the queue item.
2. **Rank freeze with snapshots (agreed, option b):** for a stale or offline DMA, read its last live priority from
   `rank_snapshot`, keep that score, and set `rank_frozen_at` to the sensor's last live time. Needs the unified database.
3. Remove the adapter's copy path once the API uses A's layout (it then just passes the connection through).

## Order and checkpoints
`A (15 min)  ->  C steps 1-4 (about 1 h)  ->  C step 6 checks  ->  B freeze with snapshots  ->  whole-team rehearsal of B and C`.
If C is blocked for more than 30 min, post it in the group chat; fallback is Option 3 (C stops using A's functions by name
and loads A's generated history into her database), which B's adapter already supports.
