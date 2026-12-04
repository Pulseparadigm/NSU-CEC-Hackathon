# Prompt for Member B - Reports, fusion, ranking

Copy everything below the line into your Claude Code session (or read it yourself).

---

You are Member B on a 3-person team building the NeuraHack 2026 "Water Loss & Leak Prioritization Command Platform" (7-hour hackathon, synthetic data). Member C already built the app on branch `c/app-ops`. Your job is the report role, the impact role and the fusion policy, replacing the built-in stand-in ranker. Work only in your folders: `app/roles/reports/`, `app/ranking/`, `app/fusion/`, plus `docs/RESPONSIBLE_DESIGN.md`. If you need a change elsewhere, ask the owner (A: ingest/temporal/hydraulic/scripts; C: api/cases/ui/docker).

## Read first (in this order)
1. `CLAUDE.md`, then `context/00_STATUS_HANDOFF.md`, `01_PROJECT_BRIEF.md`, `02_DATA_NOTES.md`, `03_PLAN_AND_DECISIONS.md` (the **fusion rule table** is your spec).
2. `app/contracts.py` - `RoleOutput`, `QueueItem`, `Factor`, `Evidence`, `PATTERN_LABELS`. Your output must validate against `QueueItem`.
3. `app/api/fallback_ranker.py` - a working but simple version of everything you build (reports dedup, impact score, rule table, confidence caps, rank freeze, crew limits, explanation and Bangla alert templates). Read it, then beat it; do not copy its shortcuts.
4. `app/api/pipeline.py` (how your function is called and what happens if it raises), `app/db.py` (tables you read).
5. `docs/TEAM_PLAN.md` (your column), problem statement sections 7, 8, 15 in `context/problem_statement_extracted.txt`.

Run it: `python run.py` (UI at http://127.0.0.1:8000), tests: `python -m pytest -q`. `GET /version` shows which fusion is active (`builtin` or `app.fusion`).

## 1. The one function the API calls (`app/fusion/__init__.py` must export)
```python
build_queue(conn: sqlite3.Connection, as_of: str | None, disabled_roles: set[str]) -> list[QueueItem | dict]
```
`conn` has `row_factory=sqlite3.Row`. Return every DMA, ranked (`rank` 1..n). If your function raises, the API falls back to the built-in ranker with `review_required` on everything, so never swallow errors silently - but also test that they don't occur.

## 2. Role 3 - Citizen reports (`app/roles/reports/`)
- Normalise Bangla / Banglish / English; fix wrong language labels; landmark and text to DMA via `landmarks` (gazetteer aliases, fuzzy). Ambiguous text such as "Mirpur" alone -> `review_flag`, never guessed. (Ingest by A writes `reports.resolved_dma_id`; you may improve the mapping.)
- Dedup: `duplicate_of` where set, TF-IDF + time similarity for the rest. **Scenario B target: the 10 burst posts collapse to about 3 unique complaints** (my built-in version only gets 6 because it matches identical text; yours should be better). Output unique count, echo ratio, burst flag. One post says "waterlogging" - do not treat it as the same complaint blindly.
- Return `RoleOutput` per DMA with evidence the operator can inspect.

## 3. Role 4 - Impact ranker (`app/ranking/`)
Critical sites within about 400 m, population, NRW kL/day band (use excess apparent loss vs the DMA's own baseline), SLA hours, crew type and capacity (CREW-N1 max 2 jobs; on the evening of 2025-12-01 only CREW-N1 is available). Multi-criteria score with an explicit factor breakdown (`Factor` list). ML is optional; a transparent score is fine and preferred.

## 4. Fusion policy (`app/fusion/`) - the scored piece
Combine the four roles (Role 1 temporal and Role 2 hydraulic come from Member A; **agree the call signature with A first**. Proposal: `app.roles.temporal.score(conn, dma_id, as_of) -> RoleOutput`, same for hydraulic. Until A delivers, call into `app/api/fallback_ranker.py` role functions or stub them.) Implement the table in `03_PLAN_AND_DECISIONS.md`:
- night flow up + gap widening + reports + old WO + fresh pressure -> physical loss likely, acoustic survey first, high confidence.
- billed up, inflow flat, negative gap, `billing_batch` -> artifact, suppress leak, meter audit.
- reports spike, metrics flat -> **verification-first**, low-medium confidence, `review_required`. (Scenario B.)
- pressure stale or offline -> **freeze rank with timestamp**, cap confidence (stale about medium, offline low), `review_required`. (Scenario C.)
- billed + inflow up, night flow flat -> demand surge, not leak.
- leak + demand surge together -> multi-cause narrative. (Scenario D.)
- a role down -> fuse the rest, show the gap, lower confidence, review required.
- case closed + metrics normal -> rank drops. (Scenario E.)

Contract details the API and UI depend on:
- `disabled_roles` (subset of `temporal`, `hydraulic`, `reports`, `impact`): mark those `RoleOutput.status="down"`, re-normalise the weights, lower confidence, set `review_required`.
- Rank freeze: the API stores each live DMA's last priority in the `rank_snapshot` table. For a stale or offline DMA, read it back, keep that score, and set `rank_frozen_at` to the last live time.
- Fill every `QueueItem` field the UI shows: `factors`, `evidence`, `alternatives` (what you considered and rejected), `caveats`, `next_step`, `human_decisions`, `confidence`, `confidence_band`, `review_required`, `freshness`, `recommended_crew`, `explanation_en`, `alert_bn`. Empty fields show as blank panels.
- Never read `ground_truth_tag`. Never emit high confidence on stale or missing data.
- Safe wording only: "suspected loss", "needs verification", "unusual pattern". The words "theft", "illegal" and "confirmed" must not appear (a test in `tests/test_api.py` checks the baseline queue).
- Explanations come from stored numbers only (templates); no invented readings. Include one Bangla alert sample (numbers in Bangla digits, DMA ids left as-is).
- Include a policy version string (`POLICY_VERSION` in `app/contracts.py`) and bump it when rules change.

## 5. Tests (`tests/`)
Fusion rules for scenarios A-E; each role switched off in turn; the stale and offline caps; report dedup on Scenario B (about 3 unique, burst flagged); safe-wording check; the whole queue validates against `QueueItem`. `python -m pytest -q` must pass on Windows and Linux; keep the 23 existing tests green.

## 6. Documents and demo
- `docs/RESPONSIBLE_DESIGN.md`: human review boundaries, no auto-dispatch, false positives (billing spike, demand surge), limitations, honest uncertainty.
- Demo role: "how the AI works" - show the roles, fusion decision, confidence and alternatives for scenarios B and C. Rehearse both twice.

## Rules
- Branch `b/...`, small PRs into `main`, never commit `.env` or tokens.
- Cross-platform: pathlib, relative paths, `encoding="utf-8"` (Bangla text).
- Blocked? Say so in the group chat immediately.
