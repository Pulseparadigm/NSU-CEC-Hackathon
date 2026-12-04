# Water Loss & Leak Prioritization Command Platform: presentation report

NeuraHack 2026 final. Written for the judges and for the team's own presentation. Every number in this report comes from the
project's own files, tests or logs (the source is named next to it). All data in the project is synthetic.

**Team:** Roza (Member A, data and signals), Sakib (Member B, reports, fusion and ranking), Ayasha (Member C, app and operations).

Live demo: https://nrw-command.onrender.com (free tier: the first request after a pause takes about a minute).
Source: GitHub repository `NSU-CEC-Hackathon`, branch `main`.

---

## 1. The project in one minute

A city water utility loses water before it is billed: leaks, meter errors, billing mistakes. The control room has few crews and
messy signals (night flow, pressure, old work orders, duplicated citizen posts).

**Our platform answers one question: which area should the next crew check first, with what evidence, and how sure are we?**

- It reads meter, pressure, work-order and citizen-report data and checks every row (bad rows are rejected and logged).
- **Four intelligence roles** score each of the 8 areas (DMAs). A **fusion policy** combines them into one ranked queue with a
  confidence and a `review_required` flag.
- When data is stale, a role is down, or only citizen posts support a claim, confidence is capped and a person must review.
- An operator opens a case, assigns it, acts, resolves it with one of four field outcomes, and every step is audited.
- **Nothing is ever dispatched, billed or switched automatically.** Wording is always "suspected loss, needs verification".

| Headline numbers | |
|---|---|
| Automated tests | **475 passed** (on `main`) |
| Areas (DMAs) | 8 |
| Daily meter rows per area | 28 (207 of the 224 are generated and labelled `source=generated`) |
| Simulated cases used to check the fusion | 600 (420 for tuning, 180 held out) |
| Fusion decisions fully right on those cases | 99.3%, with 0% missed leaks, 0% false alarms, 0 over-certain decisions |
| Load test | 20,000 connected dashboards, 171,100 requests, 0 failures |

---

## 2. Our plan

**Team of three, 7 hours** (`docs/TEAM_PLAN.md`). Each member owned a folder so nobody blocked anybody.

| Member | Owned | Scoring areas they carried |
|---|---|---|
| **Roza (A): data and signals** | `app/ingest`, Role 1 (temporal), Role 2 (hydraulic) | Ingest and scenarios (15) + half of Intelligence (25) |
| **Sakib (B): reports, fusion, ranking** | Role 3 (reports), Role 4 (impact), the fusion policy, explanations | Intelligence and fusion (25), safe wording |
| **Ayasha (C): app and operations** | API, case workflow, UI, Docker, monitoring, load test, CI | Operator app (20), Deploy/observe/load (15), Docs (10), resilience UI |

**Order of work (agreed at the start):**
1. All three agreed the **contracts** first: shared database tables, the role output shape
   `{dma_id, role, score, evidence[], freshness, confidence, as_of}`, and the API list, so stubs let everyone work in parallel.
2. A: ingest, history, scenarios, Roles 1 and 2. B: report cleaning, Roles 3 and 4, fusion, explanations. C: API, cases, UI, Docker.
3. Integrate on one database, then test the five scenarios A-E, then tune, then document, then rehearse B and C (the judge picks one live).

**Decisions we made on purpose:**
- Rules and statistics first, explainable at every step; machine learning only as an optional extra.
- The system is a **decision-support tool**: it suggests, a human decides (no auto-dispatch, no billing change, no valve control).
- Ask before assuming: every judgment number was confirmed by a person and logged in `context/03_PLAN_AND_DECISIONS.md`.

---

## 3. The data we were given, the problems in it, and how we tackled them

The Data_Pack has 8 areas, 17 daily meter rows, 5 citizen reports, 4 work orders, 3 pressure events, 5 critical sites, 5 crews,
8 gazetteer landmarks, 2 area polygons, 6 deliberately bad rows, 2 holdout rows, and 5 scenario folders (A-E).

| # | Problem in the data | Why it matters | How we tackled it |
|---|---|---|---|
| 1 | **History is far too short**: 4 days for 3 areas, 1 day for the other 5 | You cannot say "unusual" without knowing what is normal for that area | Generated 28 daily rows per area *before* the originals, labelled `source=generated`, originals untouched (section 4) |
| 2 | **6 invalid rows** (negative consumption, `not-a-timestamp`, unknown `DMA-XXX-999`, `unknown_flag`, `abc`, empty `dma_id`) | Bad data must not enter the system silently | Schema validation, then a check against the area master. All 6 rejected and logged with the reason in `ingest_rejects` |
| 3 | **Billing artifacts look like leaks** (DHN-003: billed 381 to 520.8 while inflow stays 391.5, gap -129 kL; JTR-002: billed 612 vs inflow 462) | A false leak wastes a crew | Role 1 billing-artifact test: leak score cut, next step is a meter audit |
| 4 | **Heat demand surge looks like a leak** (MDP-007 on 29 Nov) | Same | Role 1 demand-surge test: billed and inflow rise together, night flow flat; "loss plus surge" handled as one case (scenario D) |
| 5 | **Citizen reports are messy**: Bangla, English and Banglish; language labels unreliable; some without coordinates; `duplicate_of` only partly set | Ten posts may be one problem | Text normalization, language detection, gazetteer and fuzzy landmark matching, duplicate detection (`duplicate_of`, identical text, TF-IDF character n-grams), burst rule |
| 6 | **Ambiguous place names** (for example "Mirpur" alone) | Guessing the area would be wrong | Not guessed: flagged for review |
| 7 | **Only 2 of 8 areas have map polygons** | Can't map every area | Map for those two; coordinates and gazetteer used for the rest |
| 8 | **Stale and offline sensors** (scenario C overlay rows carry flags only, no values) | Old data must not look fresh | Kept the last known values and original observation time, added a `stale` flag, lowered confidence, showed degraded mode |
| 9 | **Data is from December 2025** | "Stale" can't be judged against today's clock | A **data clock** (`as_of`) that scenarios move forward, never back |
| 10 | **Odd formats**: `data_quality_flags` is `a\|b` in CSV but an array in the schema; a missing assignee is the text `null` | Easy to mis-load | Converted by schema type before validating; `null` handled |
| 11 | **Only one crew available** on the demo evening (CREW-N1, max 2 jobs) | Can't suggest 5 crews | Crew scheduling respects status, shift and `max_jobs`; every suggestion needs human confirmation |
| 12 | **`ground_truth_tag` is in the data** | Using it for ranking or tuning would be cheating | Stored in a separate `validation_labels` table that only tests read; a test checks that role code never references it |
| 13 | **Original data must stay unchanged** | Auditability | Generated rows are labelled; originals are never edited; `Data_Pack/` is read-only |

---

## 4. How much data we generated, and how we handled it

Everything generated is labelled, seeded (so every machine gets the same rows), and kept apart from the originals.

| Generated data | How many | Used for | Labelled / kept apart how |
|---|---|---|---|
| **Daily meter history** | **207 rows** (28 days x 8 areas = 224; 17 are original) | Own-baseline detection by Role 1 | `source=generated`, generator `history_v1`, copy in `data/generated/dma_metrics_history.csv` |
| **Background citizen reports** | **601 reports**, 4 Nov to 27 Nov | The normal report rate per area (Role 3's baseline) | Separate table `report_history`, never in the live queue |
| **Injected events** (to test detectors) | 4 meter events (a billing batch in BRD-005, a short leak in MOT-012, an `estimated` day in UTT-011, an `interpolated` day in MDP-019) + 2 report clusters | Detector tests | Labels only in `validation_labels` |
| **Simulated cases** | **600** (leak, billing artifact, demand surge, leak plus surge, report flood, stale leak, normal), plus Roza's separate 140-case check | Checking and tuning the fusion | Labels stay in Python, never written to the database; 420 tuning / 180 held out |
| **Complaint texts for the MuRIL model** | **360** training texts (5 labels x Bangla, Banglish, English) | Fine-tuning | Written by Claude, marked as such |
| **Labelled test texts** | **63** development texts and **30** unseen texts | Measuring the report classifier | The 30 unseen texts were never used for training |

**Noise model for the meter history** (so normal days vary realistically):
billed = anchor x weekday factor (Friday 0.97, Saturday 0.985) x (1 + N(0, 1.2%)); apparent loss = anchor loss x (1 + N(0, 6%));
inflow = billed + loss; night flow = anchor x (1 + N(0, 2%)). The "anchor" is each area's first original row that is not a billing batch.

**Report history:** Poisson arrivals at 3 x population / 40,000 per day, more in the morning and evening; mix 45% low pressure,
25% no water, 15% vague, 10% waterlogging, 5% other, in Bangla, Banglish and English with natural Bangla place endings.

---

## 5. Our internal architecture

Picture: `docs/workflow_diagram.png` (presentation) and the Mermaid chart in `docs/ARCHITECTURE.md` (technical).

```
Data_Pack files ──► INGEST ──► ONE SQLITE DB ──► 4 ROLES ──► FUSION POLICY ──► RANKED QUEUE ──► FASTAPI + UI ──► CASES + AUDIT
 (CSV, JSON)       validate,   metrics, reports,   score 0..1   conflicts, caps,   factors,          operator       owner, status,
 scenarios A-E     reject+log  work orders,        each area    review flag       evidence,         screen, map    outcome, export
                               cases, audit                                        explanations
                                                    └──────── fallback ranker if a role or the fusion fails ───────┘
                      Observability: /health /ready /metrics, JSON logs without personal data, Prometheus, Grafana
```

**The four roles** (each scored 0 to 1 per area, with evidence lines):

| Role | Owner | Question | Technique (CPU only) |
|---|---|---|---|
| 1 Temporal / NRW | Roza (A) | Is this area behaving unusually against its *own* last 28 days? | Median and MAD z-scores, CUSUM drift (k=0.5, h=5), billing-artifact test, demand-surge test |
| 2 Hydraulic / stress | Roza (A) | Are the sensors fresh? Is there pressure stress, an old work order, an SLA at risk? | Pressure events by severity and age, sensor freshness (live / stale / offline), work-order age and SLA |
| 3 Citizen reports | Sakib (B) | What do citizens say, once duplicates and echoes are removed? | Normalization, gazetteer and fuzzy matching, TF-IDF duplicate detection, keyword lexicon, burst rule (5 or more in 30 minutes), 400 m location split |
| 4 Impact ranker | Sakib (B) | How much does it matter if the problem is real? | Multi-criteria score: critical sites within 400 m, population, loss size, urgency |

**Fusion policy** (Sakib), a readable rules layer:
- `evidence = 0.6 x Role 1 + 0.2 x Role 2 + 0.2 x Role 3`
- `priority = evidence x (0.4 + 0.6 x Role 4 impact)`
- Safety caps: **reports only at most 0.6**; stale sensor at most 0.6; offline sensor at most 0.35; each missing role -0.15; conflicting signals -0.2; `review_required` below 0.5.
- Rank freeze: a stale or offline area keeps its last live priority and shows the time it was last live.
- Fallback ranker (SLA 0.7 + critical sites 0.3) if Role 1 or the fusion is down.
- Output per area: priority, confidence, `review_required`, pattern, next step, alternatives considered, caveats, a crew suggestion that needs human confirmation, an English explanation and a Bangla alert.

**Role 3 score** (draft v1, confirmed): `(1 - e^(-W/3)) x (1 - 0.5 x echo ratio) x (0.6 + 0.4 x corroboration) x viral factor`, where W adds
1.0 per distinct no-water or low-pressure message and 0.4 per vague one. Example, scenario B: 10 posts become 6 unique messages (echo 0.40).

**Role 4 impact:** `impact = 0.5 x critical sites + 0.5 x population`; site weights hospital 1.0, clinic 0.8, school 0.5;
urgency = mean of SLA pressure and work-order age; size = excess loss / 100 kL per day; the three factors are weighted equally (1/3 each).

**Stack:** Python 3.13, FastAPI + uvicorn (multi-worker), SQLite (one shared database), Pydantic, jsonschema, pandas / numpy / scipy /
statsmodels, scikit-learn, vanilla JS operator UI with a map, Prometheus + Grafana, Docker and docker compose, Locust, GitHub Actions CI, Render for the live demo.

**Case workflow:** new, assigned, acknowledged, in progress, resolved, closed, with escalation. Resolving needs one of four outcomes
(`leak_confirmed`, `no_leak_found`, `billing_error`, `false_alarm`) and saves the role scores from alert time. `GET /outcomes` exports
them as labelled rows. `GET /audit?format=csv` exports the audit trail.

---

## 6. How we set and adjusted the weights (honestly)

**We did not learn the weights from data.** There are no real confirmed leak labels, only synthetic data. Fitting weights on
simulation would only learn the simulator. So:

1. The weights are **judgment defaults**, each proposed, shown and **confirmed by a person**, then logged in the decision log.
2. We then ran a **sensitivity check** (`docs/TUNING_REPORT.md`, `scripts/tune_fusion.py`) on 600 simulated cases:
   change one setting at a time and re-score every case. Labels are never read by the policy.
3. A new value is adopted only if (a) no safety metric gets worse, (b) it is at least +1.5 points on the held-out half and not worse
   on the tuning half, and (c) it sits on a plateau. **No change met the rule, so no weight was changed.**

| Setting | What the sweep showed | Decision |
|---|---|---|
| Temporal weight (default 0.6) | 0.4 to 0.7 is a flat plateau; 0.3 starts missing leaks (2.8% on the tuning half); 0.8 and above gets worse | Keep 0.6 |
| Report-spike threshold (default 0.3) | Flat from 0.3 up; below 0.2 it gets worse | Keep 0.3 |
| Watch-list threshold (default 0.1) | Safe up to 0.15; 0.2 misses leaks (2.8%), 0.3 misses 17% to 22% | Keep 0.1 |
| Demand-only and leak-plus-surge caps | Do not change correctness; a policy choice | Keep 0.6 and 0.8 |
| Fallback ranker weights | Agreement with the full ranker is about 0.884 for any urgency weight from 0.3 to 0.9 | Keep 0.7 / 0.3 |
| **Report-only cap** | Before the cap, 13 of 86 report floods were over-certain. A cap at 0.6 gives 0, and all floods stay at 0.5 or above, so they stay visible. A penalty of 0.3 hid 73 of 86 floods under 0.5 | **Adopted: cap at 0.6** (a safety policy decision) |
| Role 1 billed-rise rule | We tried 2.0 to catch one small surge (SIM-0018). It fixed one case but is below the adoption rule | **Reverted to the original 3.0** |

Result with the current settings: **99.3% right, 0.0% missed leaks, 0.0% false alarms, 0 over-certain decisions.** Four cases are
still wrong: SIM-0018 (a leak with a very small demand surge is named a plain leak; the crew suggestion is the same) and three "normal"
days where 2 different reports trigger a verify-first flag, which is a defensible policy choice. The safety numbers (offline cap 0.35,
review below 0.5, the billing-artifact exception) stay policy and are not tuned.

---

## 7. The AI and models we used

| Component | Method | Where it runs |
|---|---|---|
| Role 1 anomaly detection | Robust statistics: median and MAD z-scores, CUSUM | Live |
| Role 2 stress score | Rules over pressure events, sensor freshness, work-order age | Live |
| Role 3 duplicate detection | TF-IDF character n-gram cosine similarity (0.8) plus `duplicate_of` plus identical text | Live |
| Role 3 complaint type | Bilingual **keyword lexicon** (Bangla, Banglish, English) | Live |
| Role 4 | Multi-criteria scoring | Live |
| Fusion | Transparent rule policy with caps | Live |
| Explanations | **Templates over stored numbers** (no free-text language model, so it cannot invent a reading) | Live |
| **Fine-tuned `google/muril-base-cased`** (Apache-2.0) | Complaint classifier, 5 labels | **On by default when the trained weights are present, with the keyword rules as the fallback**: wired into Role 3 as a second opinion (it uses its label only when it is at least 50% sure). The weights are not in git or in the Docker/Render image, so the live demo runs on the keyword rules. At the 50% threshold it changes no result yet (its probabilities are about 0.3) |

**Why no large language model:** the problem statement says explanations must cite stored evidence and not invent readings. A template can do this
by construction, runs on CPU, and is fast.

**The MuRIL experiment** (fine-tuned on CPU in about 14 minutes, 360 training texts, 8 epochs, learning rate 5e-5):

| Test on 30 unseen texts | Keyword rules | MuRIL |
|---|---|---|
| Overall | 17/30 (57%) | **24/30 (80%)** |
| Bangla script | 3/10 | **8/10** |
| English | 8/10 | **10/10** |
| Banglish | 6/10 | 6/10 |

Rules first, model only when the rules find nothing: 25/30 (83%), but that combination was chosen after seeing the result, so treat it as optimistic.
The first run (5 epochs, learning rate 3e-5) scored 77% but was undertrained; the second used settings chosen from the training loss, not from
the test score, and we report both. The model's probabilities are flat (about 0.3), so its confidence number is not meaningful, and the fixed rule "trust the model at 0.5 or more" never fires: switching the model on with that rule would give the same answers as the rules. Using it needs a different combination rule or a longer training run.

**Models we compared and did not use:** BanglishBERT (non-commercial licence; the team chose MuRIL), multilingual-E5, LaBSE, XLM-R, mDeBERTa zero-shot
(see `docs/MODEL_COMPARISON.md`), and LightGBM for the impact ranker (needs real labels).

---

## 8. Problems we faced and how we solved them

| Problem | What happened | Fix |
|---|---|---|
| **Three database layouts** | Merging A's and C's work broke the API at startup (20 test errors) | One shared database, a compatibility layer, 10 safeguard tests, a "schema freeze" rule |
| **Reports alone ranked a flood above a real leak** | Role 3 alone scored scenario B's DHN-003 at 0.42 above GUL-014 at 0.32 | Fusion corrects it using Role 1 (night flow rising in GUL, flat in DHN) |
| **Old reports kept a repaired area looking bad** (scenario E) | Complaints from before the repair still counted | Role 3 ignores reports sent before a completed repair |
| **Role 1 could see the future** | A bug let it read rows dated after the data clock | The fusion now passes the clock to Role 1 (found by the edge tests, fixed with Roza) |
| **Role 2 crashed on a pressure event with no value** | Found by the edge tests | Fixed by Roza, named in the evidence |
| **Hidden bugs** | A 132-test edge-case suite with dummy data | Found and fixed 8 robustness bugs |
| **Report floods were over-certain** | 13 of the 86 simulated report floods were above 0.6 | Report-only cap at 0.6 with an explanation |
| **UI and backend disagreed on case outcomes** | Closing a case from the UI could fail with a 422 error, and scenario E used a third list | One list of four outcomes, scenario E maps into it, and a test fails if the UI and backend lists ever differ |
| **"94% accurate" was misleading** | The rules and the test set had the same author; on 30 unseen texts it was **57%** | Reported honestly; built the MuRIL option (80%) |
| **Branches split between three people** | `main` lacked B's and A's latest work | Merged all three; main now passes 475 tests |
| **Tooling limits** | The push token had no workflow or pull-request permission; the first model download stalled; the project rules forbid touching the C: drive | Worked around them; all caches and the environment live on D: |
| **Hosting** | Vercel suits serverless, not an app with a SQLite file and workers | Deployed on Render from the Dockerfile; the start command now honours `PORT` |

---

## 9. Scenario results (the judge picks B or C live)

| Scenario | What we replay | What the system shows |
|---|---|---|
| **Baseline** | The loaded data | **DMA-GUL-014 first**: suspected physical loss, priority 0.630, confidence 0.87, next step acoustic survey |
| **A: billing spike** | JTR-002 billed 612 vs inflow 462 | Billing artifact, leak suppressed, priority 0.045, next step meter audit |
| **B: report flood** | 10 posts about Dhanmondi 27 in 18 minutes, flat meters | 6 unique messages (echo 0.40), **verification first**, confidence **capped at 0.6**, review required, priority 0.119 |
| **C: stale pressure** | GUL-014 stale since 14:32Z, MDP-007 offline since 10:05Z | GUL-014 confidence **0.56** with the rank frozen at 14:32Z; MDP-007 confidence **0.35** frozen at 10:05Z; DHN-003 unchanged; a degraded-mode banner |
| **D: heat plus leak** | MDP-007 two days in a row | Loss plus demand surge, confidence 0.80 |
| **E: case closed** | WO-8831 closed, GUL-014 back to normal | GUL-014 resolved, priority 0.000, the linked case closed with the owner preserved and an audit record |

**Resilience** (each role switched off in turn on scenario B data): the banner names the missing role, confidence drops by 0.15,
review is required for all 8 items, and with Role 1 off the fallback ranker takes over (MDP-007 confidence 0.81 to 0.53; all four off: 0.10).

---

## 10. How each judging criterion is met

The problem statement gives weights out of 100. Marks are for the judges to give; this table says what we built for each line and where to see it.

### Intelligence and fusion (25)
| The statement asks for | What we have | Where to see it |
|---|---|---|
| At least 3 distinct roles that all affect rank | **4 roles**; the formula gives each its weight | Queue item "factors" and "evidence"; `docs/ROLES_EVIDENCE.md` |
| Fusion policy handles conflict | Reports spike while meters are flat gives verification-first; leak plus surge gives two causes; billing artifact is suppressed | Scenarios A, B, D |
| Emits `confidence` or `review_required` | Both, on every item, with the reasons | Queue and `/dma/{id}` |
| Not a single global anomaly score | Four separate roles with evidence each | Role panel in the UI |

### Operator app and case workflow (20)
| Ranked queue with visible factors | Factor chips and a score breakdown per area |
| Evidence and explanations | English explanation and Bangla alert, built only from stored numbers |
| Case assign, act, resolve or escalate, with audit | Full workflow, owner shown, audit trail and CSV export, four confirmed outcomes |
| A working UI, not a notebook | Operator screen with map, degraded banner, review marker |

### Data ingest and scenarios (15)
| At least 2 source types, schema validation | 8 CSV files, a GeoJSON, and scenario JSON and CSV, all validated against `Data_Pack/schemas` |
| Invalid rows rejected and logged | **6 of 6** with reasons |
| Scenarios B and C replay correctly | Yes, and A, D, E too (section 9); `python run.py replay B` |
| Extended history labelled | 207 generated rows marked `source=generated`; `docs/DATA_NOTE.md` |

### Resilience and safe behaviour (15)
| Per-area degraded mode on stale data | Only the stale areas are capped and frozen (scenario C) |
| Fallback ranker | Takes over when Role 1 or the fusion fails |
| Human review, no auto-dispatch | `auto_dispatch: false`; every crew suggestion needs confirmation |
| Safe wording | "Suspected loss, needs verification"; tests scan English and Bangla text for accusing wording |

### Deployment, observability, load test (15)
| Reproducible deploy | `docker compose up --build`, `python run.py`, and a live Render deployment |
| Health, logs, metrics | `/health`, `/ready`, `/metrics`, JSON logs with personal data hidden, Prometheus, Grafana dashboard |
| Load-test evidence | Locust: 50 users on the real fusion had p95 12 ms and 0 failures; **20,000 connected dashboards: 171,100 requests, 0 failures, p50 3 ms, p95 81 to 110 ms** (`docs/LOAD_TEST.md`) |

### Documents and problem understanding (10)
`README.md`, `docs/DATA_NOTE.md`, `docs/RESPONSIBLE_DESIGN.md`, `docs/ARCHITECTURE.md`, `docs/LOAD_TEST.md`, `docs/ROLES_EVIDENCE.md`,
`docs/TUNING_REPORT.md`, `docs/MODEL_COMPARISON.md`, and this report.

---

## 11. Honest limits (say these out loud)

- **All data is synthetic.** Results show the pipeline behaves as designed, not that it would be accurate on a real network.
- **The weights are judgment defaults** with a sensitivity check, not learned values. Learning them needs confirmed field outcomes, which the case workflow now collects.
- **The keyword rules reach about 57% on unseen wording** (weakest on Bangla script). MuRIL reaches 80% on the same test, but it is a second opinion that is on by default only where the weights exist (not in the live demo, which uses the rules), and it changes no ranking result yet. Both the training and test texts were written by Claude, not by citizens.
- **The load test** used mostly idle connected dashboards (about 1,200 requests per second in total), with client and servers on one laptop, and it did not include writes.
- **Not yet done:** a full browser check of every screen, a GitHub CI run on this exact state, and a clean-machine run on Windows.
- **No login** on the live demo, so share the link only with the people who need it. Free instances sleep and reset on restart.
- **Bangla wording** was reviewed by one native reader (Roza) and could still improve.

---

## 12. Suggested 7-minute demo

1. (30 s) The problem and the one-line answer.
2. (60 s) The workflow picture (`docs/workflow_diagram.png`): data, four roles, fusion, app, human, outcome.
3. (90 s) **Baseline queue:** GUL-014 first, open the evidence and the explanation.
4. (90 s) **Scenario B:** replay B. DHN-003 shows verification-first, capped at 0.6, review required.
5. (90 s) **Scenario C:** replay C. GUL-014 stale and frozen at 14:32Z, MDP-007 offline, banner.
6. (60 s) **Case flow:** open a case, assign it, resolve it with an outcome, show the audit trail.
7. (60 s) Resilience and monitoring: switch Role 1 off and watch the fallback and banner; show Grafana locally.
8. (30 s) Honest limits and next steps.

**Questions you may get:** Why not a language model? Why these weights? Is 57% good enough? What happens when a sensor dies? Does it ever dispatch by itself? (Answers: sections 7, 6, 7, 9 and 11, and "never".)
