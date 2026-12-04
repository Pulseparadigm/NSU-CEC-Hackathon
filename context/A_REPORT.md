# Member A (data and signals): status report, 2026-12-04

**Bottom line:** Member A's part is finished, tested and **merged into `main`** (PR #3, last code commit de607ee).
475 tests pass on `main`; CI is green on Ubuntu, macOS, Windows and Docker.

## 1. What Member A built
| Part | File(s) | What it does |
|---|---|---|
| Data loading and validation | `app/ingest/loader.py`, `validate.py` | Checks every row against the official schemas; bad rows are rejected with a reason and kept in the rejects log (all 6 bad rows in `invalid_ingest.csv` caught) |
| 28-day history | `app/ingest/history.py` | Generated past data per area (fixed seed, labelled `generated`), so each area has its own normal; original data never changed |
| Citizen report history | `app/ingest/report_history.py` | 601 background reports (Bangla, Banglish, English) + the "usual report rate" per area, used by B's Role 3 |
| Scenario replay A-E | `app/ingest/scenarios.py` | Billing spike, report flood, stale sensors, combined stress, case closure |
| Simulated cases | `app/ingest/simulate.py` | Labelled practice cases (7 types); B's tuning tool |
| **Role 1: Temporal** | `app/roles/temporal.py` | Each area's own normal + CUSUM; detects leak, billing error, demand surge, leak plus surge |
| **Role 2: Hydraulic** | `app/roles/hydraulic.py` | Pressure events, sensor freshness (live/stale/offline), open repair jobs |

## 2. Results
| Check | Result |
|---|---|
| Full test suite (A + B + C) | **475 passed** |
| Role 1 on simulated cases | **139 / 140** |
| Full system on 600 simulated cases (B's tuning) | **99.3 %**, no missed leaks, no false alarms |
| Holdout self-test | BRD-005 flagged, UTT-011 normal: **passed** |
| Automatic checks (CI) | Ubuntu, Windows, macOS, Docker: all pass |

**The one miss (SIM-0018):** leak plus a very small demand surge (+6.5 %). Billed rose 2.72x its usual spread, below
the 3x rule. The leak is still detected and a crew is still sent. The rule is kept on purpose to avoid false alarms;
in B's 600-case test it is still the only leak-plus-surge miss.

## 3. Fixes today
| Fix | Commit |
|---|---|
| Banglish reports labelled `mixed` (was `en`); 0 disagreements with B's language check (was 196) | 13a4d3b |
| Natural Bangla place endings (পল্লবীতে, মতিঝিলে, ২৭-এ) | 4259ae3 |
| Role 2: no crash on an empty pressure value; now **skips** such events and says so in the evidence | 664e56a, de607ee |
| `field_crew` and the other expected outcomes defined in `simulate.py` (answered B's question) | 4ee5510 |
| Role 1 time filter test: data after the clock ignored, data exactly at the clock used | de607ee |

## 4. Reviews Member A did for the team
- **B's Bangla alerts:** 5 wording fixes; B applied all 5 and marked the text "reviewed by Member A".
- **Language labels:** all 757 reports checked; only 3 data pack rows are wrong (RPT-1003, 1010, 1020), kept as given.
- **Bugs found in others' code:** fusion called Role 1 without the time (fixed by B); B and C had different case
  outcome lists (fixed by B); B's keyword list missed phrases such as "আস্তে আসে" and "ড্রেন উপচে" (B added 12 words).
- **Blind test of B's Role 3:** keyword rules 17/30 (57 %) on new wording vs 94 % on B's own set; Bangla script 3/10.
  This is the honest number to report. (Written by Claude without seeing the lexicon, so not fully blind.)

## 5. Open items
| Item | Who |
|---|---|
| Merge PR #3 into `main` | done |
| Close PR #4 (outdated) | Member A |
| Rehearse the 3-minute data demo on `main` | Member A |
| Update `context/00_STATUS_HANDOFF.md` | done (PR #7) |
| Optional: improve Role 3 for Bangla script (57 % result) | B |

## 6. Where to find things
- For the team: `docs/FROM_MEMBER_A.md` (open items + blind test result), `docs/DATA_NOTE.md` (how the data was cleaned and extended)
- Blind test: `data/eval/teammate_blind.csv`
- This report: `context/A_REPORT.md`
