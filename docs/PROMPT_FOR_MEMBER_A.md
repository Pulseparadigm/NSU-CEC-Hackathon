# Prompt for Member A - Data and signals

Copy everything below the line into your Claude Code session (or read it yourself).

---

You are Member A on a 3-person team building the NeuraHack 2026 "Water Loss & Leak Prioritization Command Platform" (7-hour hackathon, synthetic data). Member C already built the app on branch `c/app-ops`. Your job is to replace the built-in stand-ins with your real ingest, history generator and two intelligence roles. Work only in your folders: `app/ingest/`, `app/roles/temporal/`, `app/roles/hydraulic/`, `scripts/`, plus `docs/DATA_NOTE.md`. If you need a change elsewhere, ask the owner (C: api/cases/ui/docker; B: reports/ranking/fusion).

## Read first (in this order)
1. `CLAUDE.md`, then `context/00_STATUS_HANDOFF.md`, `01_PROJECT_BRIEF.md`, `02_DATA_NOTES.md`, `03_PLAN_AND_DECISIONS.md`.
2. `app/contracts.py` (shared models and the plug-in contract), `app/db.py` (the SQLite schema you write into).
3. `app/api/fallback_ingest.py` - working reference for validation, rejects and scenario replay. Your version should do the same things better, not differently shaped.
4. `app/api/fallback_ranker.py` - reference for what the temporal and hydraulic roles currently do (`role_temporal`, `role_hydraulic`).
5. `docs/TEAM_PLAN.md` (your column) and the problem statement in `context/problem_statement_extracted.txt`, sections 9 and 12.

Run it: `python run.py` (UI at http://127.0.0.1:8000), tests: `python -m pytest -q`. `GET /version` shows which components are active (`builtin` or `app.ingest`).

## 1. Ingest module (`app/ingest/__init__.py` must export exactly these)
```python
load_baseline(conn, data_dir: Path) -> IngestReport | list[IngestReport] | dict
ingest_rows(conn, kind: str, rows: list[dict], source: str) -> IngestReport | dict   # note: no data_dir argument; use app.config.get_settings().data_dir for schemas
replay_scenario(conn, data_dir: Path, scenario_id: str) -> IngestReport | list[IngestReport]   # "A".."E"
```
`app/api/pipeline.py` calls these automatically once they exist. Requirements:
- Validate every row against `Data_Pack/schemas/*.schema.json`. Split `data_quality_flags` on `|`, treat the literal `null` (work-order assignee) as missing, check DMA ids against `dma_master`.
- Load the 8 baseline files in `Data_Pack/samples/`. `invalid_ingest.csv` must give exactly 6 rejects, each stored in `ingest_rejects` with a reason and the raw row.
- Write the tables in `app/db.py`. Set `dma_metrics.source` to `original`, `generated`, `scenario_X` or `overlay_flags`. Keep `observed_at` = the original observation time.
- Scenario C: set `sensor_status` per sensor (status + `last_live_at`), update `pressure_events.feed_status`, and add a flags-only metric row that carries forward the last known readings and their original `observed_at`.
- Scenario E: merge `work_order_update.json` into the work order by `wo_id`, preserve `assignee_role`, and write an audit record with `app.cases.audit.write_audit` (status, closed_at, resolution_code, notes). Then ingest `dma_metrics_normalize.csv`. Also close cases linked to that work order (see `_apply_wo_update` in the fallback).
- After any write: `app.db.advance_as_of(conn, latest_ts)` and `app.db.bump_data_version(conn)` and `conn.commit()`. If you forget the version bump, the queue serves stale data.
- Never read `ground_truth_tag` as an input anywhere. It is stored for offline validation only.

## 2. History generator (`scripts/generate_history.py`, pure Python, pathlib, utf-8, runs on Windows/macOS/Linux)
- 28 days of baseline per DMA. Originals are never changed; generated rows get `source='generated'`.
- The 3 DMAs with 4 original days (GUL-014, DHN-003, MDP-007) start 2025-11-28: generate the 28 days *before* that date. The 5 others have one original row (2025-12-01): generate the 28 days before it.
- Realistic noise around a stable own-baseline (small day-to-day wobble), apparent loss small and steady, night flow below inflow/24 in every row. The generated history must be *normal*: the leak onset, DHN billing artifact and MDP heat surge already live in the original rows and must still stand out against it.
- Document each injected pattern (leak onset, billing artifact, report clusters, stale flags) in `docs/DATA_NOTE.md`: how generated, assumptions, limitations.
- Hook it so `load_baseline` (or `python run.py --reset`) produces the extended history on a clean database.

## 3. Role 1 - Temporal / NRW anomaly (`app/roles/temporal/`)
Own-baseline z-score and CUSUM on night flow, apparent loss (inflow - metered), billing-artifact test (metered up, inflow flat, negative loss, `billing_batch`), demand-surge test (metered and inflow up together, night flow flat). Expected: GUL-014 = leak, DHN-003 (30 Nov) = artifact, MDP-007 = leak, JTR-002 scenario A = artifact. Return one `RoleOutput` per DMA: `{dma_id, role, score, evidence[], freshness, confidence, as_of}` (see `app/contracts.py`).

## 4. Role 2 - Hydraulic / stress (`app/roles/hydraulic/`)
Pressure events, sensor freshness (live/stale/offline judged against the data clock `as_of`, never wall-clock), work-order age and SLA hours. Scenario C: stale and offline must show up in `freshness` with original timestamps kept.

**Agree the call signature with Member B before writing it.** Proposal: `app.roles.temporal.score(conn, dma_id, as_of) -> RoleOutput` and `app.roles.hydraulic.score(conn, dma_id, as_of) -> RoleOutput`. B's fusion calls these.

## 5. Tests and validation (`tests/`)
- Ingest tests: baseline loads, 6 rejects with the right reasons, scenarios A-E replay from a clean DB.
- Role tests for the four expected outcomes above.
- Holdout self-test with `holdout_injection.csv` (BRD-005 night flow 14.2 = leak, UTT-011 11.1 = negative control). Supply the other fields yourself; tags are never used as input.
- Tests must pass on Windows and Linux (`python -m pytest -q`).

## 6. Later
Help C with the resilience demo (invalid ingest, stale mode). Rehearse scenarios B and C twice. In the demo you show invalid-row rejection, stale-data mode and how history was generated.

## Rules
- Branch `a/...`, small PRs into `main`, never commit `.env` or tokens.
- Cross-platform: pathlib, relative paths, `encoding="utf-8"`, no hard-coded drive letters.
- Wording: "suspected", "needs verification", never "theft" or "confirmed".
- Blocked? Say so in the group chat immediately.
