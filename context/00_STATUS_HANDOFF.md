# STATUS / HANDOFF - update this file at the end of every work session

Last updated: 2026-12-04 (by Claude, session 2 - Member C workstream). Newest entries at the top of "Progress log".

## How to start (for the next Claude)
1. Read `CLAUDE.md` (rules - especially **never touch C:**), then this folder in order: `00_STATUS_HANDOFF.md` -> `01_PROJECT_BRIEF.md` -> `02_DATA_NOTES.md` -> `03_PLAN_AND_DECISIONS.md`.
2. Env (bash): `cd /d/Hackathon; export TEMP='D:\Hackathon\.tmp' TMP='D:\Hackathon\.tmp' PIP_CACHE_DIR='D:\Hackathon\.cache\pip'; set -a; . ./.env; set +a` then use `.venv/Scripts/python`.
3. Use `python -I` when running scripts that read untrusted files. Don't print `.env` contents.
4. Commit with the attribution line the harness gives; push is configured (token stored in `.git/credentials` on D:, gitignored by nature of `.git`).

## Current state
- [x] Repo on GitHub (`main`), git remote set. Only the initial commit is pushed; later files (context/, docs/, requirements.txt, data files) are **uncommitted** unless the log says otherwise.
- [x] venv + dependencies installed (fastapi, uvicorn, pandas, numpy, scikit-learn, scipy, statsmodels, jsonschema, prometheus-client, httpx, pytest, locust, shapely, pypdf, reportlab, kaggle).
- [x] Problem statement + Data_Pack read and summarised (`context/`, `docs/NeuraHack_2026_Summary.pdf`).
- [x] **Member A (Rifa, branch `a/data-signals`) done and MERGED into `main` (PR #3, de607ee)**, on the shared schema (`app/db.py`). `app.ingest` exports the contract functions, so the API uses it automatically (`GET /version` -> `ingest: app.ingest`, `scenarios: app.ingest`): validation + reject log (invalid_ingest 6/6), 28-day metric history + report history (`report_history`, `normal_report_rate()` for Role 3), data clock, scenario replay A-E, Role 1 temporal + Role 2 hydraulic (`score()` -> RoleOutput), holdout self-test, simulated cases for fusion tuning (`app/ingest/simulate.py`), `docs/DATA_NOTE.md`. Full suite on `main`: 475 passed. DB file `data/platform.db`.
- [x] Member B merged `a/data-signals`, uses `normal_report_rates()` in Role 3 and `app.ingest.simulate` for tuning (done 2026-12-04; the old one-line `mapping.py` item was solved by C's `boundary_geojson` column instead).
- [x] **Member C workstream built (branch `c/app-ops`, uncommitted):** FastAPI app, SQLite schema + contracts, built-in ingest/scenario replay (A-E) and built-in ranker/policy, cases + audit, operator UI, resilience switches, JSON logs + PII redaction, Prometheus metrics, Dockerfile + compose (api, prometheus, grafana profile, loadtest profile), Locust test + `docs/LOAD_TEST.md`, `docs/ARCHITECTURE.md`, README, CI workflow, 23 tests passing.
- [ ] **Member B's fusion not merged yet** (Member A's ingest is plugged in, see above). Their plug-in points are in `app/contracts.py` (docstring). When `app.ingest` / `app.fusion` expose the named functions the API picks them up automatically (`GET /version` shows `components`). Until then the built-in versions in `app/api/fallback_ingest.py` and `app/api/fallback_ranker.py` serve the demo.
- [ ] Not yet done: `docs/RESPONSIBLE_DESIGN.md` (B), re-run load test after fusion lands, push + PR + tag, CI never executed on GitHub, Windows never tested.

## How to run now (macOS dev machine, session 2)
`python3 -m venv` already at `.venv`; `.venv/bin/python run.py` (UI http://127.0.0.1:8000) or `docker compose up --build`. Tests: `.venv/bin/python -m pytest -q`. Scenario CLI: `.venv/bin/python run.py replay B`. This session ran on macOS, not the Windows/D: machine the rules above describe; scratch files went to the session scratchpad.

## Requirements added by the user
- **Run the system in Docker** (primary deploy path, `docker compose up --build`); `python run.py` is the no-Docker fallback.
- **Cross-platform (Windows/macOS/Linux)** - see "CROSS-PLATFORM REQUIREMENT" in `03_PLAN_AND_DECISIONS.md`. `docs/make_summary.py` is already path-independent.
- PDF rendering to PNG works here via PyMuPDF (`import pymupdf`), output to `.tmp/pages/` - use it to visually check generated PDFs.

## Docker (installed 2026-12-04)
- Docker Desktop 4.101 / Engine 29.10.1 / Compose 5.8.1. Program in `D:\Docker\app`, data (vhdx) in `D:\Docker\data`. Not on the Windows PATH: prepend `D:\Docker\app\resources\bin` per command (PowerShell: `$env:Path = "D:\Docker\app\resources\bin;$env:Path"`). Docker Desktop must be running. `hello-world` verified.
- Team split + timeline: `docs/TEAM_PLAN.md` (3 members: A data+signals, B reports+fusion+ranking, C app+ops).

## Open questions for the user
- Team member names for `docs/TEAM_PLAN.md` (placeholders A/B/C).
- Git history still contains the zip/PDF files pushed earlier; purge needs a force-push (user has not decided).
- Team size / do teammates need to run it? UI language (English UI + Bangla alert sample is the default plan).

## Gotchas
- Windows + Git Bash; no `gh`, no Node, no poppler (cannot render PDFs to images; extract text with pypdf).
- Claude Code's own temp/task-output files go to C: and cannot be redirected from inside a session.
- The harness working directory can drift (it moved into Data_Pack/samples after a `cd`); use absolute paths.
- `Data_Pack/` is original input - do not modify. `__MACOSX/` and `Data_Pack.zip` are junk from the download.

## Progress log
- 2026-12-04 (Member A): history generator, data clock + scenario replay, Role 1 + Role 2, holdout self-test, data note. `python -m app.ingest --scenario B C`, `python scripts/show_signals.py --scenario C --evidence`.
- 2026-12-04 (macOS, Member A): built `app/ingest` (validate.py coerces CSV strings per schema then jsonschema + unknown-DMA check; loader.py inserts or logs to `ingest_rejects`; db.py tables). `ground_truth_tag` goes to `validation_labels`, never into `dma_metrics`. `observed_at` column ready for scenario C carry-forward rows. Baseline: 8 files load, invalid_ingest 6/6 rejected with one reason each.
- 2026-12-04: git init + GitHub connect; Kaggle CLI set up; read PDF + Data_Pack; installed deps; wrote context/ and docs summary PDF.
- 2026-12-04 (session 2, user is Member C): built everything in the Member C column of `docs/TEAM_PLAN.md` (see Current state). Verified: Docker build + compose up (api healthy, Prometheus scraping, Grafana dashboard renders), scenarios A-E replay, all 6 invalid rows rejected + logged, load test 0 failures (50 and 200 users). Known weak spots: queue latency numbers are cache-dominated (see LOAD_TEST.md); built-in ranker thresholds are hand-set; with only 1-4 days of history most DMAs show `insufficient_data` until A's generator lands.

- 2026-12-04 (branch b/reports-cleaning, NOT committed yet): Member B Task 1 done - app/roles/reports/{normalize,language,mapping,pipeline}.py + tests/test_reports_cleaning.py (32 tests green). Run: python -m app.roles.reports.pipeline ; pytest. Next: Task 2 (dedup + burst, Role 3).
- 2026-12-04 (branch b/reports-cleaning): Member B Task 2 done - Role 3 in app/roles/reports/{lexicon,dedup,role3}.py, reads Member A's SQLite DB (python: role3.run(conn)); scenario B result matches plan (10 reports, 6 unique, echo 0.40, 1 supply issue, burst). tests/test_role3.py (36 tests); full suite 100 passed. Lexicon + v1 scoring numbers are DRAFT pending user confirmation (see decision log). Next: Task 3 (Role 4 impact ranker).
- 2026-12-04 (branch b/reports-cleaning): lexicon fixes applied (129 tests). Labelled eval set data/eval/complaint_eval.csv (63 texts, needs teammate label check) + scripts/eval_complaints.py; rules-only baseline 94% (optimistic: same author as the rules). docs/MODEL_COMPARISON.md compares candidate models; NO model installed - user chooses. Next: teammate checks labels + writes ~30 blind texts; user picks model(s) to test; then Task 3 (Role 4 impact ranker).
- 2026-12-04 (branch b/reports-cleaning): Member B Task 3 done - Role 4 in app/ranking/impact.py (factor breakdown, NRW band, next step) + app/ranking/crews.py (crew-limited scheduling, human confirmation); tests/test_impact.py; full suite 158 passed. Draft numbers in decision log pending user confirmation. Next: Task 4 fusion policy (combine Roles 1-4, review_required, stale freeze, fallback ranker). Teammate is writing the labelled texts (docs/LABELING_GUIDE.md); BanglishBERT fine-tuning comes after fusion.
- 2026-12-04 (branch b/reports-cleaning): Member B Task 4 done - fusion policy in app/fusion/policy.py (rules for scenarios A-E, stale/offline caps, role-down fallback, rank_frozen_at option a, crew suggestions needing human confirmation). Role 3 now ignores reports sent before a completed repair (fixes scenario E). tests/test_fusion.py; full suite 182 passed. Draft numbers pending confirmation are in the decision log. Next: API/UI hook-up with Member C (fusion.policy.run(conn)), then Task 4b tuning if time, then Task 5 explanations (Bangla alert) and Task 6 notes.
- 2026-12-04 (branch b/reports-cleaning): Reviewed C's branch (c/app-ops) by merging it on a LOCAL branch only (b/with-c-merge): the push token has no workflow scope, so C's CI file cannot travel through this branch. Known: with A + C merged, 20 API tests error until C applies docs/DB_INTEGRATION_PLAN.md (one database layout). B delivered role3.resolved_reports, scenario B breakdown text, fusion adapter. Next for B: wait for C's step 1-2, then rank freeze with snapshots; Task 5 (explanations + Bangla alert); tuning; BanglishBERT after the teammate's labelled texts.

## Branch layout on the dev machine (Member B)
- `b/reports-cleaning` (local) = what is pushed to origin/b/reports-cleaning: A + B work, no CI file. Work and push from here.
- `b/with-c-merge` (local ONLY, never push): same plus Member C's branch merged, used to test the real API. Pushing it fails because the GitHub token has no `workflow` scope and C's branch contains .github/workflows/ci.yml. To push merges through GitHub use a pull request on the website, or give the token the workflow permission.
- 2026-12-04 (session 3, C): merged A (`a/data-signals`) and B (`b/reports-cleaning`) into `c/db-unify` and made them work together. 240 tests pass (23 API + A's + B's). Verified end to end: `/version` = app.ingest + app.fusion; baseline GUL-014 #1, MDP-007 #2 suspected loss; replay B -> DHN-003 report cluster, review required; replay C -> GUL stale 0.56 frozen 14:32Z, MDP-007 offline 0.35 frozen 10:05Z; Docker compose from an empty volume healthy with 0 error logs; CLI `run.py reset` / `run.py replay B` work; load test with real fusion 0 failures, `/queue` p95 12 ms. See `docs/ARCHITECTURE.md` section "One database".
- Open: B's `docs/RESPONSIBLE_DESIGN.md`; B to drop the adapter's copy path (now unused); scenarios A, D, E not re-verified through the UI with the real fusion (E has an automated API test); old databases need a Reset (warned in `/ready`).
- 2026-12-04 (branch b/reports-cleaning): Task 5 done (app/fusion/explain.py, tests/test_explain.py, adapter fills explanation_en + alert_bn), docs/RESPONSIBLE_DESIGN.md, docs/ROLES_EVIDENCE.md (generated). Full suite 240 passed. Pending: Bangla review of explain.py wording; C's DB unification; snapshot rank freeze; tuning; BanglishBERT after labelled texts.
- 2026-12-04 (branch b/integrate, pushed as origin/b/integrated): Member B - (a) Role 3 uses Member A's per-DMA normal report rate (report_history; DMAs without history are labelled 'default' 1/6 h); (b) rank freeze from the API's rank_snapshot (option b): a stale/offline DMA keeps its last live priority, closed cases and the fallback ranker ignore snapshots, rank_frozen_at = last live time; (c) safeguard tests for the one-database layout (tests/test_db_compat.py). Full suite 289 passed on the integrated code. Next: tuning harness on app.ingest.simulate (adopt new numbers only if clearly better on the held-out half), then BanglishBERT after the labelled texts; Docker/requirements changes for a model need Member C.

## Branch layout update (Member B)
- Work line is now `b/integrate` (C's c/db-unify + B's work), pushed to origin as `b/integrated` (new commits do not touch .github/workflows, so the token without workflow scope can push them). `b/reports-cleaning` (older, pushed) and `b/with-c-merge` (local) are superseded.
- 2026-12-04 (branch b/integrate): tuning harness + sensitivity report done (docs/TUNING_REPORT.md, tests/test_tuning.py). No constants changed. Next: user decisions listed in the decision log; BanglishBERT after the labelled texts (needs C for Dockerfile/requirements).
- 2026-12-04 (edge-case testing, Member B): tests/test_edge_cases.py (130+ dummy-data cases + 40 random mixtures) found 8 bugs in B's code, all fixed (report with null channel/language, unreadable report time, crew with null capacity/shift times, no data clock, site without coordinates, snapshot out of range / non-numeric); 2 issues for Member A as documented xfails: (1) app/roles/hydraulic.py crashes on a pressure event with NULL pressure_kpa, (2) app/roles/temporal.py lets a metric row dated AFTER the data clock influence today's decision. Independent check on A's 601 generated reports: keyword rules 78.2% (bn 78.8, mixed 66.7, en 92.5), 12 missing words would lift to 99.7% (NOT applied, waits for user + Bangla reader); area mapping 601/601. Suite: 438 passed + 2 xfailed.
- 2026-12-04 (branch b/integrate, uncommitted): report-only cap turned ON at 0.6 (user confirmed), caveat text + 2 new fusion tests; 444 passed, 2 xfailed. Checked git: only new remote commit is a/data-signals 664e56a (Role 2 crash fix). No Bangla-review or blind labelled-text files found in git yet (data/eval/teammate_template.csv is empty, complaint_eval.csv has 0 teammate-checked rows). TUNING_REPORT.md needs re-run with the cap on.

- 2026-12-04: 12 lexicon words + MAX_DISTANCE 5 applied (user confirmed); rules now 100% on A's 601 generated reports, 97% on B's own set. Next: model plan (MuRIL / XLM-R fine-tuning) awaiting user go-ahead and teammate's labelled texts; A to fix hydraulic NULL pressure, temporal ts>as_of, confirm field_crew (docs/FOR_MEMBER_A.md).
- 2026-12-04 (branch b/integrate): pushed cap + regenerated tuning report (802f068: 99.3% right, 0 over-certain floods on 600 simulated cases). Then added the four-outcome rule, alert-time role scores and GET /outcomes (463 passed, 2 xfailed); committed locally, NOT pushed yet.
- 2026-12-04 (branch b/integrate): Role 1 NEW_BILLED_RISE_SD 3.0 -> 2.0 (SIM-0018 fixed), tuning report regenerated, 464 passed. Committed locally; push held until the user has read A's comments on PR #1 (token cannot read PR comments).


## UI redesign (session note)
Frontend rewritten (`app/ui/index.html|styles.css|app.js`), light theme, sidebar navigation, drawer + modals. Backend untouched; 240 tests pass. Verified in headless Chrome: case workflow with required-field checks, scenarios B/C, resilience confirm/cancel, read-only mode, map click, mobile/tablet width, 0 console errors. Open: priority-band thresholds (0.50/0.25/0.10) need team confirmation; not yet committed.

## PR #5 status (2026-12-04)
PR #5 (`c/db-unify` -> `main`) is open; CI passed on Ubuntu, macOS, Windows and the Docker smoke test. Verified: 245 tests, B/C rehearsal through the UI (35/35), 20,000 simultaneous idle-ish dashboards (see docs/LOAD_TEST.md for limits).
Still open (people, not code): merge decision; B to review the edit to `tests/test_fusion_adapter.py` and write `docs/RESPONSIBLE_DESIGN.md`; team names for `docs/TEAM_PLAN.md`; revoke the GitHub tokens pasted earlier; confirm the display priority cut-offs (0.50/0.25/0.10); press Reset before the final demo (demo cases currently in the database).
- 2026-12-04 (b/integrate): merged A's data-signals + C's c/db-unify, applied A's review items, Role 1 rule back to 3.0, 472 tests pass; pushed to origin/b/integrated. main (PR #5) still lacks B's and A's latest work - team to merge b/integrated into main.

- 2026-12-04: MuRIL fine-tuned and measured (see 03 decision log and docs/MODEL_COMPARISON.md): 80% vs rules 57% on the 30-text blind set; not wired into ranking; weights not in git. Full report: python docs/make_member_b_report.py -> docs/MemberB_Full_Report.pdf (gitignored).
- 2026-12-04: MuRIL now wired into Role 3 (optional, off by default, no effect yet at threshold 0.5).
- 2026-12-04: MuRIL ON by default when weights exist (COMPLAINT_MODEL=off to disable); Docker/fresh clone = rules.

## Member A final status (2026-12-04, after PR #3 merged; `main` 654de29)
- Everything from Member A is in `main`; 475 tests pass on `main`; CI green on Ubuntu, macOS, Windows + Docker.
- Today's A fixes: Banglish reports labelled `mixed` (13a4d3b); natural Bangla place endings (4259ae3); Role 2 skips pressure events without a value and names them in the evidence (664e56a, de607ee); `field_crew` etc. defined in `simulate.py` (4ee5510); Role 1 `ts <= as_of` edge tested.
- Results: Role 1 139/140 simulated cases (only miss SIM-0018: +6.5 % surge on top of a leak, 2.72 sd vs the 3 sd rule, kept on purpose; still the only leak+surge miss in B's 600-case tuning, 99.3 %).
- Reviews for the team: B's Bangla alerts (5 fixes, applied); 757 report language labels checked (only Data_Pack RPT-1003/1010/1020 doubtful, kept as given); blind set `data/eval/teammate_blind.csv` (30 texts, Claude-written without seeing the lexicon): rules 17/30 = 57 %, Bangla script 3/10.
- All A notes for the team: `docs/FROM_MEMBER_A.md`. Data method: `docs/DATA_NOTE.md`.
- Open (people): close PR #4 (superseded by PR #5); rehearse demo on `main` (`python run.py --reset`, then rejects, GUL-014 history, scenario C).
