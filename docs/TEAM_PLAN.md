# Team plan - 3 members, 7 hours

Replace `A`, `B`, `C` with real names. Times are hours from the start of the final (T+0:00 to T+7:00).
Product spec: `context/01_PROJECT_BRIEF.md`. Technical plan: `context/03_PLAN_AND_DECISIONS.md`.

| | Member A - Data and signals | Member B - Reports, fusion, ranking | Member C - App and operations |
|---|---|---|---|
| Name | _fill in_ | _fill in_ | _fill in_ |
| Owns | `app/ingest`, `app/roles/temporal`, `app/roles/hydraulic`, `scripts/` | `app/roles/reports`, `app/ranking`, `app/fusion` | `app/api`, `app/cases`, `app/ui`, `Dockerfile`, `docker-compose.yml`, `.github/`, `docs/` |
| Score areas | Ingest and scenarios (15) + half of Intelligence (25) | Intelligence and fusion (25) + safe wording | Operator app (20), Deploy/observe/load (15), Docs (10), Resilience UI (15) |

Rule: only edit files in your own folders. Need a change elsewhere? Ask the owner or open a small pull request.

## Together: T+0:00 - T+0:45 - contracts (all three, one screen)
- [ ] Agree SQLite tables (dma_metrics incl. `source` = original/generated, reports, work_orders, pressure_events, cases, audit_log, ingest_rejects).
- [ ] Agree the **role output shape**: `{dma_id, role, score, evidence[], freshness, confidence, as_of}`.
- [ ] Agree the **API**: `POST /ingest/*`, `POST /scenarios/{A-E}/replay`, `GET /queue`, `GET /dma/{id}`, `POST /cases`, `POST /cases/{id}/transition`, `GET /audit`, `GET /health`, `/ready`, `/metrics`.
- [ ] Skeleton repo pushed to `main`; each member creates a branch `a/...`, `b/...`, `c/...`.
Output: `app/contracts.py` (Pydantic models) + stubs so nobody waits on anyone.

## Member A - Data and signals
| Time | Task | Done when |
|---|---|---|
| 0:45-1:30 | Ingest all 8 baseline files; validate against `Data_Pack/schemas`; split `data_quality_flags` on `\|`; treat `null` assignee; reject + log the 6 rows of `invalid_ingest.csv` | Baseline loads; rejects table has 6 rows with reasons |
| 1:30-2:15 | History generator: 28 days per DMA, noise, injected leak onset, billing artifact; rows labelled `source=generated`; originals untouched | 3 DMAs and 5 DMAs all have 28-day baselines |
| 2:15-3:00 | **Role 1** temporal: own-baseline z-score + CUSUM on night flow, apparent loss, billing-artifact test, demand-surge test | GUL = leak, DHN = artifact, MDP-007 = leak, JTR (A) = artifact |
| 3:00-3:45 | **Role 2** hydraulic: pressure events, sensor freshness (live/stale/offline vs as-of clock), WO age and SLA | Scenario C overlay applied: stale flags + original timestamps kept |
| 3:45-4:30 | Scenario replay CLI/API for A-E (E merges WO by `wo_id`, keeps owner, writes audit) | `replay B`, `replay C` run end to end from a clean DB |
| 4:30-5:30 | Tests: ingest, roles, holdout self-test (`holdout_injection.csv`, tags never used as input) | pytest green on Windows + Linux |
| 5:30-6:15 | Data note (how history was generated, assumptions, limits); help C with resilience demo (invalid ingest, stale mode) | `docs/DATA_NOTE.md` done |
| 6:15-7:00 | Rehearse B and C; fix bugs | Two clean rehearsals |

## Member B - Reports, fusion, ranking
| Time | Task | Done when |
|---|---|---|
| 0:45-1:30 | Report cleaning: normalise Bangla / Banglish / English, fix language labels, landmark -> DMA via gazetteer (fuzzy aliases); ambiguous text (e.g. "Mirpur") -> `review` | Every sample report maps to a DMA or review flag |
| 1:30-2:15 | **Role 3** dedup + burst detection: `duplicate_of` + TF-IDF/time similarity; unique complaints, echo ratio, burst flag | Scenario B: 10 posts -> about 3 unique complaints, burst flagged |
| 2:15-3:15 | **Role 4** impact ranker: critical sites within ~400 m, population, NRW kL/day band, SLA, crew type + capacity (CREW-N1 max 2 jobs) | Score + factor breakdown per DMA |
| 3:15-4:15 | **Fusion policy** with the rule table in `03_PLAN_AND_DECISIONS.md`; emits `confidence` and `review_required`; stale/offline cap; rank freeze with timestamp; role-down handling; fallback ranker | B -> verification-first; C -> capped confidence + frozen rank |
| after fusion (if time) | **Tuning:** sensitivity check of weights/caps; calibration on simulated cases from Member A's generator (never `ground_truth_tag`); true rank-freeze snapshot; fine-tune BanglishBERT once the teammate's labelled texts exist (rules stay as fallback) | Stability table; new weights adopted only if clearly better; model kept only if it beats rules on the blind set |
| 4:15-5:00 | Explanations: templates from stored numbers only; alternatives considered; English text + Bangla alert sample; safe wording check | Each queue item has evidence, caveat, next step |
| 5:00-5:45 | Tests for fusion rules A-E and for each role switched off; policy + model version string | pytest green |
| 5:45-6:15 | Responsible-design note (human review boundaries, false positives, limits) | `docs/RESPONSIBLE_DESIGN.md` done |
| 6:15-7:00 | Rehearse B and C; own the "how the AI works" part of the demo | Two clean rehearsals |

## Member C - App and operations
| Time | Task | Done when |
|---|---|---|
| 0:45-1:30 | FastAPI app, config via `.env`/env vars, `/health`, `/ready`, `/metrics`, JSON logs with PII redaction; `Dockerfile` + `docker-compose.yml` (api, prometheus) | `docker compose up --build` serves `/health` |
| 1:30-2:30 | Cases + audit: assign / acknowledge / in progress / escalate / resolve with owner, status, reason; audit export | Cases API tested with a stub queue |
| 2:30-3:30 | API endpoints against the contracts; wire real roles/fusion as they land | `GET /queue` returns real ranked items |
| 3:30-5:15 | **Operator UI**: ranked queue with factor chips, DMA map (SVG), evidence panel, case actions, degraded-data banner, review-required marker | Flow detect -> explain -> assign -> close works in browser |
| 5:15-5:45 | Resilience toggles in the UI/API (role off, DB read-only snapshot) | Role-down demo works |
| 5:45-6:15 | Locust load test on `/queue`; report p50/p95 and error rate in `docs/LOAD_TEST.md`; Prometheus scrape shown | Report saved |
| 6:15-6:45 | README (setup, one command, load Data_Pack, confirm health), architecture diagram, CI (ubuntu/windows/macos tests) | Fresh clone launches by README alone |
| 6:45-7:00 | Final check on a clean clone; tag release | Tag pushed |

## Sync points (everyone, 10 minutes)
| Time | Check |
|---|---|
| T+2:00 | Roles 1-3 print scores; API returns stub queue; merge to `main` |
| T+4:00 | Fusion + real queue in UI; scenarios B and C replay |
| T+6:00 | Feature freeze. Only bug fixes after this. Clean-clone test |

## Demo roles (last hour)
- **Driver (C):** runs the UI and the scenario replay.
- **AI explainer (B):** shows roles, fusion decision, confidence, alternatives.
- **Data / resilience (A):** shows invalid-row rejection, stale-data mode, how history was generated, load test result if asked.
Rehearse both **B (report flood)** and **C (stale pressure)** twice; the judge picks one.

## Git workflow
- One branch per person; pull requests into `main`; squash merge; keep PRs under about 1 hour of work.
- Commit messages say what and why. Never commit `.env` or tokens.
- If a teammate is blocked, post it in the group chat immediately; do not wait for the next sync.

## If time runs short (cut line)
Keep: roles 1-3, fusion, ranked queue, cases with audit, scenarios B and C, one resilience demo, Docker launch, README.
Drop first: Bangla alert polish, ML ranker (use the multi-criteria score), map polygons, Grafana, macOS CI.
