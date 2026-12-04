# Data note

How the platform loads and checks the data, how the short history was extended, and what the time-series signals can and cannot tell you. All data is synthetic (NeuraHack 2026 Data_Pack).

## 1. Ingest and validation
- Sources loaded: `dma_master`, `dma_metrics`, `citizen_reports`, `work_orders`, `pressure_events`, `critical_sites`, `crews`, `landmark_gazetteer` (CSV), polygon boundaries (GeoJSON), and the scenario files (CSV and JSON).
- Each row is checked against its schema in `Data_Pack/schemas`. CSV text is first converted to the declared type (numbers, integers, UTC timestamps; `ok|stale` becomes a list of flags; an empty value or the literal `null` becomes missing). The schema then checks required fields, allowed values, minimums and ID patterns. Finally the `dma_id` must exist in `dma_master`.
- A bad row is **rejected and logged** in `ingest_rejects` (kind, source, row number, reason, raw row). It is never silently fixed or dropped. `invalid_ingest.csv` is loaded with `source = invalid_ingest` and gives 6 of 6 rejects:

| Row | Problem | Logged reason |
|---|---|---|
| 1 | negative consumption | `metered_consumption_kl: -50.0 is less than the minimum of 0` |
| 2 | bad timestamp | `ts: invalid UTC timestamp 'not-a-timestamp'` |
| 3 | unknown DMA | `dma_id: unknown DMA 'DMA-XXX-999' (not in dma_master)` |
| 4 | unknown flag | `data_quality_flags.0: 'unknown_flag' is not one of [...]` |
| 5 | non-numeric | `metered_consumption_kl: 'abc' is not of type 'number'` |
| 6 | empty `dma_id` | `dma_id: 'dma_id' is a required property (empty or missing)` |

- Duplicate keys, such as a second metric row for the same DMA and timestamp, are rejected rather than overwritten.
- Timestamps are stored in UTC. A timestamp without a timezone is rejected.
- **`ground_truth_tag` is never stored with the metrics.** The shared `dma_metrics.ground_truth_tag` column stays empty; the tag goes to a separate `validation_labels` table that only tests and the self-test read. A test checks that the role code never references it.
- Storage is the team's shared SQLite schema (`app/db.py`); Data_Pack names map to tables `citizen_reports` -> `reports`, `landmark_gazetteer` -> `landmarks`. After every write the data clock moves forward and the data version is bumped, so the API's queue cache refreshes.

## 2. History extension (generated rows)
The pack has 4 days for 3 DMAs and 1 day for the other 5. That is too short to compare a DMA with its own normal behaviour. `app/ingest/history.py` (version `history_v1`) adds synthetic daily rows **before** each DMA's first original row, so every DMA has 28 daily rows (2025-11-04 to 2025-12-01).

- **Labelled:** generated rows have `source = generated` (generator version `history_v1`). Original rows are not changed. A copy is in `data/generated/dma_metrics_history.csv`.
- **Anchor:** each DMA's first original row that is not flagged `billing_batch`. Its billed volume, night flow and apparent loss (inflow minus billed) set the DMA's normal level.
- **Noise model:**
  - billed = anchor × weekday factor (Friday 0.97, Saturday 0.985) × (1 + N(0, 1.2 %))
  - apparent loss = anchor loss × (1 + N(0, 6 %))
  - inflow = billed + loss
  - night flow = anchor × (1 + N(0, 2 %)), kept below inflow / 24
- **Injected events**, so the detectors are tested on more than the pack's own examples. Their labels are kept in `validation_labels`, never in the metrics.
  - DMA-BRD-005, 2025-11-15: billing batch (billed +30 %, inflow flat, flag `billing_batch`).
  - DMA-MOT-012, 2025-11-10 to 11-13: a short leak, repaired on 11-14 (night flow +35 %; 60 % of the extra night flow × 24 h shows up in the daily gap).
  - DMA-UTT-011, 2025-11-20: flag `estimated`. DMA-MDP-019, 2025-11-22: flag `interpolated`.
- **Reproducible:** a fixed random seed per DMA (from the generator version and DMA ID), so every machine produces the same rows.

## 2b. Citizen-report history (generated)
- `app/ingest/report_history.py` (`report_history_v1`) writes about 600 synthetic background reports (2025-11-04 to 11-27) into the table `report_history`. They are **not** put in the live `reports` table, so old background reports never reach the queue or the 24-hour "current reports" window.
- **Rate:** reports per day follow a Poisson distribution, 3 × population / 40 000 (about 1 every 8 hours for an average DMA), with more reports in the local morning and evening.
- **Mix:** low pressure 45 %, no water 25 %, vague 15 %, waterlogging 10 %, other 5 %. Bangla (label `bn`), Banglish (label `mixed`) and English (label `en`) are all included, and every label matches Member B's language detector. Bangla place names take the natural "in/at" ending (পল্লবীতে, মতিঝিলে, জনসন রোডে, ধানমন্ডি ২৭-এ; rule `bn_locative` in report_history.py) instead of a separate "এ". (The Data_Pack itself has 3 doubtful labels: RPT-1003 is all Bangla script but labelled `mixed`; RPT-1010 and RPT-1020 are Banglish labelled `en`. They are kept as given and B's check flags them.) 60 % of reports have coordinates near the DMA.
- **Injected clusters** (labels in `validation_labels`):
  - MOT-012, 10–11 Nov: 9 complaints during its generated leak (a corroborated cluster);
  - UTT-011, 20 Nov: 7 social posts in 25 minutes, mostly copies, with flat metrics (a viral false alarm).
- `normal_report_rate(conn, dma_id)` returns the **median** daily count ÷ 24, so cluster days do not inflate it. It replaces Role 3's fixed placeholder of 1 per 6 hours; the values range from about 1 per 24 hours (MOT-012) to 1 per 5 hours (MDP-007).

## 2c. Simulated cases (for checking and tuning fusion)
- `app/ingest/simulate.py` (`simulate_v1`) builds labelled cases on 2025-12-02 for DMAs with a clean history: leak, billing artifact, demand surge, leak + surge, report flood with flat metrics, leak with a stale or offline feed, and normal. Magnitudes are random within stated ranges, so some cases are hard.
- Each case runs on a fresh in-memory copy of the baseline. **Labels stay in Python and are never written to the database.** `split()` gives a tuning set and a holdout set; new fusion weights should only be adopted if they are also better on the holdout set.
- Role 1 check (`python scripts/simulate_cases.py`, 140 cases): 139 correct. The miss is a leak with a very small same-day demand surge. This check found and fixed one gap: a surge that starts on the same day as a leak was reported as a leak only.

## 3. Data clock and scenarios
The data is from December 2025, so "stale" is judged against a **data clock** (`as_of` in `app_state`), not the computer's clock. Loading the baseline sets it to the latest event (2025-12-01T16:14Z). Each scenario replay moves it forward, never backwards, so B and C can be replayed together on one baseline.

| Scenario | What the replay does | Clock after |
|---|---|---|
| A | adds the JTR-002 2 Dec row (billed 612, inflow 462, flag `billing_batch`) | 2025-12-02 00:00Z |
| B | adds 10 DHN-003 reports (17:00–17:18Z) and a flat 18:00Z metric check | 2025-12-01 18:00Z |
| C | stores the sensor feed status (GUL stale since 14:32Z, MDP-007 offline since 10:05Z); updates `pressure_events.feed_status`; for each flag-only overlay row, **copies the last known values** into a new 18:00Z row (`source = overlay_flags`) flagged `stale`, keeping the original observation time in `observed_at`; global ingest status = degraded | 2025-12-01 18:00Z |
| D | adds MDP-007 on 2 Dec (leak) and 3 Dec (heat surge) | 2025-12-03 00:00Z |
| E | merges the WO-8831 update by `wo_id` (status, closed_at, resolution, notes); the owner `crew_lead_night` is kept; the change (old and new values) is written to `audit_log`, and open cases linked to WO-8831 are closed and audited; adds GUL-014 on 2 Dec (night flow 18.9, back to normal) | 2025-12-02 00:00Z |

Running a scenario a second time is skipped and reported, not applied twice. Every replay is recorded in `audit_log`.

## 4. Time-series signals (Role 1 temporal, Role 2 hydraulic)
**Role 1** compares the latest row with the DMA's **own** last 28 days. The baseline uses the median and MAD (robust to a few odd days) and leaves out rows flagged `billing_batch`, `stale`, `estimated` or `interpolated`.
- **Night flow and apparent loss** are expressed as z-scores against that baseline.
- **CUSUM on night flow** detects a sustained rise and the day it started. GUL-014's rise is dated 2025-11-29.
- **Billing artifact:** billed up, inflow flat and a negative gap, or the `billing_batch` flag. The leak score is cut to 20 % and the advice is a meter or billing audit, not a crew.
- **Demand surge:** billed and inflow rise together while night flow and the gap stay flat, against the baseline or against the previous day.
- **Both at once:** leak and surge together are reported as `multi_cause` (scenario D).
- **Confidence** goes down with a short history and with estimated or interpolated flags. It is capped at 0.5 when the values are stale and at 0.25 when they are offline.

**Role 2** combines three things:
- pressure events: open events count fully; events that ended in the last 72 h count half; weighted by severity;
- sensor freshness: live, stale, offline, or unknown when the DMA has no sensor in the data;
- open work orders: type, age and SLA hours left.

An open pressure event that started before a recorded repair counts half until the sensor confirms recovery. Confidence follows the sensor state: live 0.85, stale 0.5, offline 0.25, unknown 0.45.

Results against the pack (all covered by tests in `tests/`):

| Case | Role 1 result |
|---|---|
| GUL-014, 1 Dec | suspected physical loss, night flow z +8.7, gap z +17, onset 29 Nov |
| DHN-003, 30 Nov | billing artifact (gap −129 kL), leak score suppressed |
| MDP-007, 29 Nov / 30 Nov | demand surge / suspected physical loss |
| JTR-002, scenario A | billing artifact |
| DHN-003, scenario B | metrics flat (normal): the report flood is not backed by the meters |
| GUL-014 + MDP-007, scenario C | confidence capped at 0.5; sensors stale / offline |
| MDP-007, scenario D | multi_cause (suspected loss + demand surge) |
| GUL-014, scenario E | back to normal, score 0.92 → 0.01 |

**Holdout self-test** (`python scripts/holdout_selftest.py`): the holdout file gives only night flow, so the other fields are filled from the DMA's own median (inflow = billed + usual gap). A detection can therefore only come from the given night flow. The tags are removed before injection and used only to score the result. BRD-005 (14.2 kL/h) is flagged as suspected loss, and UTT-011 (11.1 kL/h, negative control) stays normal: 2 of 2 pass.

## 5. Assumptions and limits
- **The history is synthetic and simple:** no seasonality beyond the weekday factor, and no trends. Real baselines would be noisier, and the thresholds (z ≥ 3, CUSUM h = 5) would need tuning on real data.
- **Small minimum spread:** the noise in the generated history is small, so sd floors stop a perfect baseline from producing huge z-scores. Even so, the pack's own leaks give very large z values. Treat z as a ranking signal, not a probability.
- **Daily data:** a daily row cannot show when within the day a leak started; night flow is one value per day.
- **SLA hours** in `work_orders.csv` are treated as a snapshot at baseline load and reduced as the data clock advances.
- **Sensors:** only three DMAs have pressure sensors in the data. The others are marked `unknown`, not `live`, and get lower confidence.
- **No proof:** these signals point to a *suspected loss* or an *unusual pattern* that needs field verification. They do not prove a leak, theft or illegal use, and nothing is dispatched or changed automatically.

## 6. How to reproduce
```
python -m app.ingest                      # baseline + generated history -> data/platform.db (same DB as the API)
python -m app.ingest --scenario B C       # ... then replay scenarios
python -m app.ingest --export-history     # write data/generated/dma_metrics_history.csv
python scripts/show_signals.py --scenario C --evidence
python scripts/holdout_selftest.py
python scripts/simulate_cases.py
python -m pytest -q
```
The API (`python run.py`) calls the same functions automatically: `GET /version` shows `"ingest": "app.ingest"`.
