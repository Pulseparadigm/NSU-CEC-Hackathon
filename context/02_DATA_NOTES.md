# Data notes (verified by reading the Data_Pack)

All synthetic. Zone codes (GUL, MDP...) are NOT area abbreviations. Timestamps are UTC (`Z`); Bangladesh = UTC+6. **Measure change against each DMA's own baseline**, never absolute levels. `ground_truth_tag` is for offline validation ONLY - never use it in ranking/inference.

## Files (Data_Pack/)
| Path | Rows | Notes |
|---|---|---|
| samples/dma_master.csv | 8 DMAs | GUL-014, DHN-003, MDP-007, UTT-011, JTR-002, BRD-005, MOT-012, MDP-019 |
| samples/dma_metrics.csv | 16 | 4 days (28 Nov-1 Dec 2025) for GUL/DHN/MDP-007; 1 day (1 Dec) for the other 5. **Must be extended; mark generated rows; keep originals unchanged** |
| samples/citizen_reports.csv | 5 | mixed bn/en/mixed; language labels unreliable; some no lat/lon; `duplicate_of` only partly set |
| samples/work_orders.csv | 4 | missing assignee is the literal string `null` |
| samples/pressure_events.csv | 3 | PE-4401 GUL open-ended since 2025-12-01T14:00Z |
| samples/critical_sites.csv | 5 | clinics, schools, hospital |
| samples/crews.csv | 5 | on 2025-12-01 evening ONLY CREW-N1 (acoustic, max 2 jobs) is available; N2 busy; day crews off shift |
| samples/landmark_gazetteer.csv | 8 | aliases pipe-separated (Bangla/English/Banglish); incomplete; ambiguous text (e.g. "Mirpur" alone) -> flag for review, don't guess |
| samples/dma_boundaries.geojson | 2 polygons | only GUL-014 and MDP-007 |
| samples/invalid_ingest.csv | 6 | must ALL be rejected + logged: negative consumption, bad timestamp, unknown DMA, unknown flag, non-numeric, empty dma_id |
| samples/holdout_injection.csv | 2 | BRD-005 night_flow 14.2 (leak onset), UTT-011 11.1 (negative control); only night_flow given - supply other fields yourself; documented self-test |
| schemas/*.schema.json | 10 | `data_quality_flags` is a pipe-separated string in CSV, an array in schema. Enum: ok, estimated, stale, interpolated, billing_batch |
| scenarios/A..E | | see below |

## Metric semantics (from Data_Pack/README.md)
- Daily row at `T00:00:00Z` describes the day starting then. `night_flow_kl_h` = min overnight flow, constant within a day. Intraday overlay (B at 18:00Z) is a point-in-time check carrying the same day's night flow.
- **Apparent loss = inflow_kl - metered_consumption_kl.** Small and steady normally; widens when a leak starts.
- Night flow < inflow_kl/24 in every row.
- `billing_batch`: metered consumption up, inflow flat -> apparent loss NEGATIVE = artifact, not a leak.
- Heat demand surge: metered AND inflow up together, night flow flat, apparent loss about the same.

## Patterns seen in the data
- **GUL-014:** night flow 18.2 -> 19.1 -> 19.8 -> 21.5; apparent loss 35 -> 42 -> 55 -> 72 kL; reports + open pressure event + WO-8831 (open since 18 Nov). Real leak building.
- **DHN-003:** 30 Nov billed 381 -> 520.8 with inflow 391.5 -> loss -129.3, flag billing_batch = artifact.
- **MDP-007:** 29 Nov heat surge (billed+inflow up, night flow flat 15.2); 30 Nov night flow 22.8 and inflow 708 with billed 552.5 = leak.
- **JTR-002 (scenario A):** billed 612 vs inflow 462 on 2025-12-02 -> artifact.

## Scenarios
| ID | Files | Expected behaviour |
|---|---|---|
| A | scenario_a_billing_spike/dma_metrics_overlay.csv | artifact vs physical loss; adjust confidence |
| B | scenario_b_report_flood/citizen_reports_burst.csv (10 reports, DHN-003, 17:00-17:18Z, many duplicates, one says waterlogging) + dma_metrics_overlay.csv (flat: night 12.4, inflow 391.5, billed 382) | dedup; verification-first; no over-certainty |
| C | scenario_c_stale_pressure/pressure_feed_status.json | GUL-014 stale (last live 14:32Z), MDP-007 offline (last live 10:05Z), DHN-003 live. Overlay rows carry flags only: KEEP last known metric values + original observation timestamps, add `stale` flag, lower confidence, show degraded mode |
| D | scenario_d_combined_stress/dma_metrics_overlay.csv | MDP-007 2 Dec (night 24.1, leak) and 3 Dec (heat surge) -> multi-cause narrative |
| E | scenario_e_case_closure/work_order_update.json + dma_metrics_normalize.csv | merge WO-8831 closure by wo_id, preserve owner, audit status/closed_at/resolution_code/notes; ingest GUL-014 2 Dec (night 18.9) and refresh rank |

## Data-note obligations (deliverable)
Document: how history was generated (e.g. 28 days per DMA, noise model, injected leak onset / billing artifact / report clusters / stale flags), assumptions, limitations. Generated rows must be labelled (planned column `source = generated`).

## Design consequence
Data is from Dec 2025, so the app needs an **"as-of" data clock** (advanced by scenarios), not wall-clock time, to judge staleness.
