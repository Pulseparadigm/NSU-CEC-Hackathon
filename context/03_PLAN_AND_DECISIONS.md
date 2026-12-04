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
- 2026-12-04 (confirmed by user, Member B): Banglish list keeps 'tole'; 'cap', 'rat', 'kam' stay STRONG (not weak); 'tola' removed; language detection stays as implemented (script + Banglish word list).
- 2026-12-04 (confirmed by user, Member B): Role 3 output shape {dma_id, role, score, evidence, freshness, confidence, as_of}; burst = >=5 reports within 30 min in one DMA; baseline report rate uses a documented default now (swap to Member A's generated history later); keyword list for complaint types is drafted by Claude and checked by a Bangla reader before use.
- 2026-12-04 (confirmed by user, Member B): duplicate_of is trusted only when both reports map to the same DMA; across different DMAs do NOT merge and flag both for review. Default normal report rate = 1 report per 6 hours per DMA (documented placeholder in one config constant; replace with Member A's generated history later).
- 2026-12-04 (confirmed by user, Member B): Role 3 counts per DMA. 'no water', 'low pressure' and vague 'help water' = ONE supply issue per DMA (with severity breakdown + unique messages + channels + echo ratio); waterlogging and mixed reports (e.g. RPT-B-0006) stay separate as 'unclear'; vague reports count as supply evidence with LOWER weight.
- 2026-12-04 (confirmed by user, Member B): Role 3 splits a DMA's supply reports into separate issues when coordinates exist and reports are more than 400 m apart; when location is only known at DMA level the evidence must say 'location is only known to DMA level, so the number of separate leaks is unknown' and the next step is a whole-DMA survey. Included in docs/make_member_b_pdf.py (Member B guide, Task 2).
- 2026-12-04 (A): ingest stores timestamps as UTC ISO strings, flags pipe-joined; `source` column on every data row (original/generated/scenario_x/api); `ground_truth_tag` split into a `validation_labels` table so roles cannot read it by accident; duplicate (dma_id, ts) metric rows are rejected, not overwritten. Paths via `DATA_DIR` / `DB_PATH` env vars (`app/ingest/paths.py`).
- 2026-12-04 (A): history = 28 daily rows/DMA BEFORE the originals (seeded, `history_v1`), injected events for detector tests. Data clock stored in table `data_clock`, moves forward only; scenario C stale rows copy last values with original `observed_at`. Role 1 uses median/MAD own-baseline z + CUSUM (k=0.5, h=5); sensors with no data are `unknown`, not `live`. SLA hours in work_orders are a snapshot at baseline load.
- 2026-12-04 (confirmed by user, Member B): Role 3 output matches Member A's role shape: {dma_id, role, version, score 0..1, evidence[{code,text,...}], freshness, confidence, as_of, details} (pattern optional).
- 2026-12-04 (DRAFT, NOT yet confirmed by user - Role 3 v1 choices by Claude): (1) message-level duplicates use duplicate_of (same DMA), identical text and wording similarity >= 0.8 inside the 30 min window; the earlier idea 'same complaint type + close in time' was DROPPED because the issue step already groups by type (keeps unique_messages = 6 for scenario B). (2) lookback window for 'current' reports = 24 h; freshness 'live' if newest report <= 6 h old else 'stale', 'none' if no reports. (3) score = (1-exp(-W/3)) * (1-0.5*echo) * (0.6+0.4*corroboration) * viral_factor, viral_factor = 1-0.4*social_share when a burst exists; W = sum of supply weights of distinct messages (no_water 1.0, low_pressure 1.0, vague 0.4). (4) confidence starts 0.8; -0.2 if fewer than 2 distinct supply messages; -0.3*unclear share; -0.1 if avg mapping confidence < 0.8; -0.15 if freshness stale; clamped 0.2-0.9; no reports -> 0.5. (5) when some supply reports have no coordinates, the evidence says they were assumed to be at the same place and the number of leaks may be higher. (6) lexicon in app/roles/reports/lexicon.py is a DRAFT pending Bangla-reader review.
- 2026-12-04 (confirmed by user, Member B): Role 3 time windows - reports older than 24 h are not current; freshness is 'live' if the newest report is within 6 h, otherwise 'stale' ('none' if no reports).
- 2026-12-04 (confirmed by user, Member B): (1) message-level duplicates do NOT use 'same complaint type close in time' (dropped; the issue step groups by type). (3) Role 3 score formula stays as v1; known limit: Role 3 alone ranks the DHN-003 report flood (0.42) above GUL-014 (0.32) - fusion must correct this using Role 1 (night flow rising in GUL, flat in DHN); re-tune only if fusion cannot. (4) Role 3 confidence -0.1 when a burst exists and social share >= 70% (scenario B confidence 0.77 -> 0.67). (5) Keyword lexicon is shown to the user for Bangla-reader review; stays DRAFT until reviewed.
- 2026-12-04 (confirmed by user, Member B): NO model is downloaded, installed or used until the user has compared candidates and chosen one. The hybrid (rules + embedding model + rules fallback) stays the plan; model choice is the user's. Lexicon fixes applied (proximity rule MAX_DISTANCE=3, 'dry' needs a supply word, 'জমে' replaced by water phrases, 'জলের' added, joined spellings + 'supply' added, dirty-water reports stay unclear); 129 tests pass.
- 2026-12-04 (confirmed by user, Member B): order = teammate writes + labels texts (150-200 train incl. a blind test set; if fewer, she writes all) while Claude builds Task 3 (impact ranker) and fusion FIRST; fine-tune BanglishBERT only after fusion works and keep the rules as the fallback. Model sharing: 'Docker image through git' - interpretation to confirm: Dockerfile + labelled CSV + training script in git, weights NOT in git. Model choice leaning: BanglishBERT (needs csebuetnlp normalizer); non-commercial licence noted.
- 2026-12-04 (confirmed by user, Member B): model sharing = Option A. Git holds Dockerfile + labelled CSVs + training script; docker build downloads the base model and fine-tunes it, so the weights live inside the image and never in git. Labelling guide for the teammate: docs/LABELING_GUIDE.md (template data/eval/teammate_template.csv).
- 2026-12-04 (confirmed by user, Member B): Role 4 impact ranker rules - critical-site weights hospital 1.0 / clinic 0.8 / school 0.5 within 400 m; NRW band = Role 1 excess loss +/-30%; the three top-level factors (impact, urgency, size) start with EQUAL weights kept in one place; next step by pattern: suspected physical loss -> acoustic survey, billing artifact -> meter audit, reports only -> field verification.
- 2026-12-04 (DRAFT, NOT yet confirmed by user - Role 4 v1 choices by Claude): (1) 'impact' factor = 0.5*critical sites + 0.5*population (population scaled by the largest DMA); (2) 'size' = Role 1 excess loss / 100 kL/day, capped at 1; (3) 'urgency' = mean of Role 2 SLA component and work-order-age component; (4) a 'field_verification' job may be done by an acoustic_survey OR pressure_survey crew; (5) Role 4 confidence = Role 1 confidence (0.5 if missing, capped 0.6 when a loss is suspected but no band exists); (6) Role 4 score means 'consequence if real', NOT proof: a quiet DMA still scores above 0 (e.g. DMA-MDP-019 0.167 from population alone), so the fusion policy MUST combine it with evidence from Roles 1-3 before ranking; (7) crew scheduling never dispatches: every suggestion carries requires_human_confirmation=True.
- 2026-12-04 (confirmed by user, Member B): the five Role 4 draft numbers are accepted as written (impact = 0.5 sites + 0.5 population; size = excess loss / 100 kL/day capped at 1; urgency = mean of Role 2 SLA and work-order-age components; field_verification may use an acoustic OR pressure-survey crew; Role 4 confidence follows Role 1, capped 0.6 when a loss is suspected but no band exists). Branch b/reports-cleaning approved for push.
- 2026-12-04 (confirmed by user, Member B): fusion 'rank frozen' = option (a) first (flag + confidence cap + 'last live HH:MM' label, rank computed from last-known data); option (b) (true snapshot of the rank at last-live time) only if time remains. Scenario D data is included in fusion tests. Still open: evidence weights/priority formula and confidence caps.
- 2026-12-04 (confirmed by user, Member B): fusion defaults accepted - evidence = 0.6*Role1 + 0.2*Role2 + 0.2*Role3; priority = evidence * (0.4 + 0.6*Role4 score); confidence caps: stale sensor <= 0.6, offline <= 0.35, missing role -0.15, conflicting signals -0.2, review_required below 0.5. These are judgment defaults (no data behind them). Planned follow-up if time remains: sensitivity check, then calibration on simulated cases from Member A's generator (never on ground_truth_tag).
- 2026-12-04 (confirmed by user, Member B): the follow-up tuning steps are part of the plan - after fusion works: (1) sensitivity check of weights/caps, (2) calibration on simulated cases from Member A's generator (adopt new weights only if clearly better on held-out cases; ground_truth_tag is never used for tuning). Fusion v1 draft choices by Claude (pending confirmation): report-spike rule fires from Role 3 score >= 0.3 or a burst; demand-only cap 0.6; leak+demand cap 0.8; items below priority 0.1 stay on the watch list EXCEPT a billing artifact, which always keeps its meter-audit suggestion; fallback ranker = 0.7*SLA urgency + 0.3*critical-site share.
- 2026-12-04 (confirmed by user, Member B): tuning scope = tune the STATISTICAL numbers by simulation (evidence weights, report-spike threshold, demand/leak+demand caps, watch-list operating point shown as a curve for the user to pick, fallback weights); SAFETY numbers stay policy (offline cap 0.35, review below 0.5, billing-artifact exception). The four fusion draft numbers are PROVISIONAL until tuned. Order: (1) hook fusion to Member C's API/UI, (2) Task 5 explanations + Bangla alert, (3) tuning harness on simulated cases (adopt only if clearly better on held-out half; user confirms), (4) BanglishBERT fine-tuning after the teammate's labelled texts. Branch b/reports-cleaning approved for push.
- 2026-12-04 (branch b/reports-cleaning): Member C's API branch (c/app-ops) exists and calls app.fusion.build_queue(conn, as_of, disabled_roles) on ITS DB layout (reports/landmarks/app_state), which differs from Member A's ingest layout (citizen_reports/landmark_gazetteer/data_clock; sensor_status column as_of vs updated_as_of). Claude built app/fusion/adapter.py: canonical() makes a read-only in-memory copy in ingest layout (nothing written to the API DB, ground_truth_tag never copied) and build_queue() converts the fusion result to QueueItem dicts (pattern mapping, factors, evidence, role_outputs with status down/no_data, recommended_crew needing human confirmation, alert_bn still None until Task 5). Tests: tests/test_fusion_adapter.py (29) - both layouts give identical queues. OPEN for the team: (1) which DB layout is the system of record; (2) C's prompt says scenario B target 'about 3 unique complaints' - ours is 10 posts -> 6 unique messages -> 3 kinds (no water 6, low pressure 2, vague 1) -> 1 supply issue + 1 unclear; (3) C's app/contracts.py POLICY_VERSION fusion-policy-0.1 should be bumped by C (shared file); (4) C expects rank_snapshot-based freeze (option b), we do option (a) first; (5) c/app-ops not merged into b/reports-cleaning yet (user approval needed).
