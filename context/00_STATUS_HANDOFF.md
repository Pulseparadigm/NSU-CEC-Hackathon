# STATUS / HANDOFF - update this file at the end of every work session

Last updated: 2026-12-04 (by Claude, session 1). Newest entries at the top of "Progress log".

## How to start (for the next Claude)
1. Read `CLAUDE.md` (rules - especially **never touch C:**), then this folder in order: `00_STATUS_HANDOFF.md` -> `01_PROJECT_BRIEF.md` -> `02_DATA_NOTES.md` -> `03_PLAN_AND_DECISIONS.md`.
2. Env (bash): `cd /d/Hackathon; export TEMP='D:\Hackathon\.tmp' TMP='D:\Hackathon\.tmp' PIP_CACHE_DIR='D:\Hackathon\.cache\pip'; set -a; . ./.env; set +a` then use `.venv/Scripts/python`.
3. Use `python -I` when running scripts that read untrusted files. Don't print `.env` contents.
4. Commit with the attribution line the harness gives; push is configured (token stored in `.git/credentials` on D:, gitignored by nature of `.git`).

## Current state
- [x] Repo on GitHub (`main`), git remote set. Only the initial commit is pushed; later files (context/, docs/, requirements.txt, data files) are **uncommitted** unless the log says otherwise.
- [x] venv + dependencies installed (fastapi, uvicorn, pandas, numpy, scikit-learn, scipy, statsmodels, jsonschema, prometheus-client, httpx, pytest, locust, shapely, pypdf, reportlab, kaggle).
- [x] Problem statement + Data_Pack read and summarised (`context/`, `docs/NeuraHack_2026_Summary.pdf`).
- [x] Member A (Rifa, branch `a/data-signals`) task 1 done: `app/ingest/` (schema validation, reject+log, SQLite store) + `tests/test_ingest.py` (9 passing). Run `python -m app.ingest` to rebuild `data/neurahack.db` from the baseline.
- Member A's detailed work log: `context/A_DATA_SIGNALS_LOG.md` (keep it updated).
- [x] Member A all planned build tasks done (history, scenario replay A-E, Role 1 temporal, Role 2 hydraulic, holdout self-test, `docs/DATA_NOTE.md`, 32 tests). Remaining for A: integrate with B (fusion) and C (API), rehearse. Team contracts (`app/contracts.py`) still not agreed - A's role output shape is documented in the A log.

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
- 2026-12-04 (branch b/reports-cleaning, NOT committed yet): Member B Task 1 done - app/roles/reports/{normalize,language,mapping,pipeline}.py + tests/test_reports_cleaning.py (32 tests green). Run: python -m app.roles.reports.pipeline ; pytest. Next: Task 2 (dedup + burst, Role 3).
- 2026-12-04 (branch b/reports-cleaning): Member B Task 2 done - Role 3 in app/roles/reports/{lexicon,dedup,role3}.py, reads Member A's SQLite DB (python: role3.run(conn)); scenario B result matches plan (10 reports, 6 unique, echo 0.40, 1 supply issue, burst). tests/test_role3.py (36 tests); full suite 100 passed. Lexicon + v1 scoring numbers are DRAFT pending user confirmation (see decision log). Next: Task 3 (Role 4 impact ranker).
- 2026-12-04 (branch b/reports-cleaning): lexicon fixes applied (129 tests). Labelled eval set data/eval/complaint_eval.csv (63 texts, needs teammate label check) + scripts/eval_complaints.py; rules-only baseline 94% (optimistic: same author as the rules). docs/MODEL_COMPARISON.md compares candidate models; NO model installed - user chooses. Next: teammate checks labels + writes ~30 blind texts; user picks model(s) to test; then Task 3 (Role 4 impact ranker).
- 2026-12-04 (branch b/reports-cleaning): Member B Task 3 done - Role 4 in app/ranking/impact.py (factor breakdown, NRW band, next step) + app/ranking/crews.py (crew-limited scheduling, human confirmation); tests/test_impact.py; full suite 158 passed. Draft numbers in decision log pending user confirmation. Next: Task 4 fusion policy (combine Roles 1-4, review_required, stale freeze, fallback ranker). Teammate is writing the labelled texts (docs/LABELING_GUIDE.md); BanglishBERT fine-tuning comes after fusion.
- 2026-12-04 (branch b/reports-cleaning): Member B Task 4 done - fusion policy in app/fusion/policy.py (rules for scenarios A-E, stale/offline caps, role-down fallback, rank_frozen_at option a, crew suggestions needing human confirmation). Role 3 now ignores reports sent before a completed repair (fixes scenario E). tests/test_fusion.py; full suite 182 passed. Draft numbers pending confirmation are in the decision log. Next: API/UI hook-up with Member C (fusion.policy.run(conn)), then Task 4b tuning if time, then Task 5 explanations (Bangla alert) and Task 6 notes.
- 2026-12-04 (branch b/reports-cleaning): Reviewed C's branch (c/app-ops) by merging it on a LOCAL branch only (b/with-c-merge): the push token has no workflow scope, so C's CI file cannot travel through this branch. Known: with A + C merged, 20 API tests error until C applies docs/DB_INTEGRATION_PLAN.md (one database layout). B delivered role3.resolved_reports, scenario B breakdown text, fusion adapter. Next for B: wait for C's step 1-2, then rank freeze with snapshots; Task 5 (explanations + Bangla alert); tuning; BanglishBERT after the teammate's labelled texts.

## Branch layout on the dev machine (Member B)
- `b/reports-cleaning` (local) = what is pushed to origin/b/reports-cleaning: A + B work, no CI file. Work and push from here.
- `b/with-c-merge` (local ONLY, never push): same plus Member C's branch merged, used to test the real API. Pushing it fails because the GitHub token has no `workflow` scope and C's branch contains .github/workflows/ci.yml. To push merges through GitHub use a pull request on the website, or give the token the workflow permission.
- 2026-12-04 (branch b/reports-cleaning): Task 5 done (app/fusion/explain.py, tests/test_explain.py, adapter fills explanation_en + alert_bn), docs/RESPONSIBLE_DESIGN.md, docs/ROLES_EVIDENCE.md (generated). Full suite 240 passed. Pending: Bangla review of explain.py wording; C's DB unification; snapshot rank freeze; tuning; BanglishBERT after labelled texts.
