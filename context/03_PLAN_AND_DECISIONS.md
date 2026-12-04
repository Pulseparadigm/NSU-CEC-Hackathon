# Implementation plan and decisions

## Decisions made (change only with a reason, log it below)
- **Stack:** Python 3.13 + FastAPI + SQLite (file inside D:\Hackathon) + static HTML/JS UI served by FastAPI. No Node on this machine. Map = SVG from centroids/polygons (works offline).
- **Environment:** venv at `D:\Hackathon\.venv`; deps in `requirements.txt` (already installed).
- **Data clock:** an "as-of" timestamp advanced by scenario replay; staleness is judged against it.
- **No auto-dispatch anywhere.** Fusion emits `confidence` and `review_required`.
- **Model/policy versions** returned in API responses.

## CROSS-PLATFORM REQUIREMENT (user decision, 2026-12-04)
The project must run on Windows, macOS and Linux. Rules for all code and docs:
- Pure Python + web stack only; no OS-specific dependencies. Dev machine is Windows, but never assume it.
- Use `pathlib` and relative paths from the project root; **no hard-coded `D:\` or `C:\` paths in code, configs or docs** (the D:-only rule in CLAUDE.md is about *this* machine's environment variables, not the code).
- **PRIMARY deploy path = Docker (user decision 2026-12-04): `docker compose up --build`** - identical on Windows/macOS/Linux and is what the judges' "reproducible launch" check should use. Dockerfile on a slim Python image; compose also starts Prometheus (+ optional Grafana) for observability and a `loadtest` profile (Locust). Data_Pack is mounted read-only; SQLite lives in a named volume; config via `.env`; container healthcheck hits `/health`; non-root user; pinned versions.
- Fallback path (no Docker, also used for fast dev on this machine): `python run.py` (cross-platform launcher: venv, loads Data_Pack, starts API+UI). Never make PowerShell/bash the only way to start; `run.ps1`/`run.sh` wrappers optional.
- Same code, same config in both paths: only env vars differ (`DATA_DIR`, `DB_PATH`, `PORT`). Add a compose smoke test to CI.
- Paths via env vars with relative defaults (e.g. `DATA_DIR`, `DB_PATH`); config in `.env` (see `.env.example`, never commit real secrets).
- Open files with explicit `encoding="utf-8"` (Bangla text!); normalise line endings; tests must pass on all three OSes (CI matrix on GitHub Actions: ubuntu, windows, macos).
- Pin dependency versions in `requirements.txt` before submission.

## Architecture
ingest (CSV/JSON/scenarios, schema validation, reject+log) -> store (SQLite) -> roles -> fusion policy -> ranked queue -> API+UI -> observability.

## Intelligence roles (all must affect rank)
1. **Temporal/NRW anomaly:** own-baseline night-flow z-score + CUSUM; apparent loss; billing-artifact test; demand-surge test.
2. **Hydraulic/stress:** pressure events, sensor freshness (live/stale/offline), WO age, SLA hours.
3. **Citizen reports NLP:** normalise BN/Banglish/EN, dedup (duplicate_of + TF-IDF/time similarity), landmark->DMA via gazetteer, burst vs corroborated, ambiguous -> review.
4. **Impact ranker:** critical sites within ~400 m, population, NRW kL/day band, SLA, crew type/capacity (multi-criteria; ML optional).
5. Explanation (optional): templates from stored numbers only; EN + Bangla alert sample.

## Fusion rules (policy layer)
| Signals | Decision | Confidence |
|---|---|---|
| night flow up + gap widening + reports + old WO + fresh pressure | physical leak likely; acoustic survey first | high |
| billed up, inflow flat, gap negative, billing_batch | artifact; suppress leak; meter audit / NRW analyst | leak score down |
| reports spike, metrics flat | verification-first | low-medium, review_required |
| pressure stale/offline | freeze rank + timestamp banner, cap confidence | stale ~medium, offline low; review_required |
| billed+inflow up, night flow flat | demand surge, not leak | medium |
| leak + demand surge together (D) | multi-cause narrative | medium-high |
| a role down | fuse the rest, show gap, fallback ranker | lowered + review |
| case closed + metrics normal (E) | close case, refresh rank, keep audit | rank drops |

## Case workflow
New -> Assigned -> In progress -> Escalated -> Resolved/Closed. Every transition writes an audit record (who, when, reason/notes). Roles: coordinator, crew lead, NRW analyst. Scenario E merges WO updates by `wo_id` preserving owner.

## Resilience demos (do at least one, plan 3)
invalid ingest reject+log; stale/offline per-DMA degraded mode; role-down toggle -> fallback ranker; DB issue -> cached read-only snapshot.

## Deploy / observe / test
Primary: `docker compose up --build` (see CROSS-PLATFORM section). **Docker is NOT installed on the dev machine yet**, and Docker Desktop stores its disk image on C: by default - unresolved, see STATUS; until Docker works locally, develop with `python run.py` and write the Docker files carefully (untested files lose points). `/health`, `/ready`, `/metrics` (Prometheus), JSON logs with PII redaction, Locust load test on the prioritization API (report p50/p95 + errors) saved in `docs/`. Secrets only via `.env`.

## 7-hour timeline
0:00-0:45 skeleton, SQLite, ingest+validation, history generator | 0:45-2:00 roles 1-3 | 2:00-3:00 impact ranker + fusion + crew-constrained picks + explanations | 3:00-4:00 API + cases + audit + scenario replay | 4:00-5:15 UI | 5:15-6:00 resilience, metrics, load test, run script | 6:00-7:00 docs + rehearse B and C.
**Cut line:** keep roles 1-3, fusion, queue, cases, scenarios B/C, one resilience demo. Drop first: Bangla polish, ML ranker, polygons, compose.

## Planned code layout (create as you build)
```
app/            FastAPI app: ingest/, roles/, fusion/, ranking/, cases/, api/, ui/ (static)
run.py          cross-platform one-command launcher (primary entry point)
Dockerfile, docker-compose.yml   second launch path (same on all OSes)
.github/workflows/ci.yml         test matrix: ubuntu / windows / macos
scripts/        replay_scenario.py, generate_history.py (pure Python, pathlib)
tests/          ingest, roles, fusion, scenarios B/C
docs/           summary PDF, architecture, data note, responsible-design note, load-test report
data/           generated/derived data (not the original Data_Pack)
```

## Decision log
- (initial) Chose SQLite+FastAPI+static UI for simplicity and offline demo. Reason: 7h, CPU only, no Node.
- 2026-12-04 (A): ingest stores timestamps as UTC ISO strings, flags pipe-joined; `source` column on every data row (original/generated/scenario_x/api); `ground_truth_tag` split into a `validation_labels` table so roles cannot read it by accident; duplicate (dma_id, ts) metric rows are rejected, not overwritten. Paths via `DATA_DIR` / `DB_PATH` env vars (`app/ingest/paths.py`).
- 2026-12-04 (A): history = 28 daily rows/DMA BEFORE the originals (seeded, `history_v1`), injected events for detector tests. Data clock stored in table `data_clock`, moves forward only; scenario C stale rows copy last values with original `observed_at`. Role 1 uses median/MAD own-baseline z + CUSUM (k=0.5, h=5); sensors with no data are `unknown`, not `live`. SLA hours in work_orders are a snapshot at baseline load.
- 2026-12-04 (C): **Plug-in architecture.** API calls `app.ingest.*` and `app.fusion.build_queue` if they exist, else built-in `app/api/fallback_*`. Reason: three people build in parallel; nobody blocks. Fusion exceptions auto-degrade to the fallback ranker (`ranker=fallback`, all items review_required).
- 2026-12-04 (C): **Queue cache keyed by data version** (bumped by every writer via `app.db.bump_data_version`). Reason: cheap load handling; cost: load-test latency is cache-dominated (documented). Writers that forget to bump will serve stale queues.
- 2026-12-04 (C): **Rank freeze** implemented via `rank_snapshot` (last score while feed was live); stale/offline DMAs keep it and show the freeze time. Confidence caps: stale 0.5, offline 0.3.
- 2026-12-04 (C): **Case statuses** extended to new/assigned/acknowledged/in_progress/escalated/resolved/closed; escalate needs a reason, assign needs an assignee, resolve needs a resolution code. A scenario E closure of a linked work order auto-closes linked cases (audited as `system:`).
- 2026-12-04 (C): **DB read-only demo** is simulated (flag in memory): queue from cached snapshot (memory + `queue_snapshot.json`), writes return 503. State is per-process and resets on restart.
- 2026-12-04 (C): `requirements.txt` pinned to the versions installed in `.venv`; dev/test extras in `requirements-dev.txt`. `data/*.db*` and the snapshot are gitignored; other files under `data/` may be committed (A's generated CSVs).
- 2026-12-04 (C): Docker image bakes `Data_Pack/` in (compose also mounts it read-only) so `docker run` works standalone. Python 3.13-slim.
- 2026-12-04 (A): **A adopted C's shared schema** (`app/db.py`) and contract: `app.ingest` exports `load_baseline(conn, data_dir)` (now includes the 28-day history), `ingest_rows(conn, kind, rows, source)`, `replay_scenario(conn, data_dir, id)`, returning `IngestReport`. Ground truth goes to A's extra table `validation_labels` (shared column left NULL). Views `citizen_reports`/`landmark_gazetteer` kept for B's code. Roles expose `app.roles.temporal.score` / `app.roles.hydraulic.score(conn, dma_id, as_of) -> RoleOutput`; pattern names aligned (`multi_cause`, `insufficient_data`). Reason: C's API/UI/tests already used this schema; fewest changes overall.
- 2026-12-04 (A): generated reports (report_history, simulated cases) label Banglish as `mixed` (was `en`, copied from the Data_Pack). The schema allows `mixed`, and B's `label_agrees` treats it as Banglish: 0 label disagreements with B's detector (was 196). Data_Pack labels are kept as given; 3 doubtful ones (RPT-1003, RPT-1010, RPT-1020) are flagged by B's check.
- 2026-12-04 (A): generated Bangla reports use natural place endings (`bn_locative`: vowel sign -> তে, consonant -> ে, number -> -এ, া -> য়) instead of "{place} এ". Checked on b/integrated: B's complaint types and area mapping are identical for all 259 Bangla reports; 290 tests pass.
