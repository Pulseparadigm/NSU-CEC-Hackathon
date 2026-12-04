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
- Single entry point `python run.py` (cross-platform launcher: creates/uses venv, loads Data_Pack, starts API+UI). Do NOT make PowerShell/bash the only way to start. Thin `run.ps1`/`run.sh` wrappers are optional.
- `docker compose up` is the second documented path (identical on all OSes); Dockerfile uses a slim Python image.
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
One documented run command (+ docker-compose file; **Docker is NOT installed here**, and Docker Desktop defaults to C: - unresolved, see STATUS). `/health`, `/ready`, `/metrics` (Prometheus), JSON logs with PII redaction, Locust load test on the prioritization API (report p50/p95 + errors) saved in `docs/`. Secrets only via `.env`.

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
