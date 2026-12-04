# Architecture and data flow

```mermaid
flowchart LR
  subgraph Sources
    DP[Data_Pack samples<br/>8 CSV + geojson]
    SC[Scenarios A-E<br/>CSV / JSON]
    UP[Upload / API<br/>CSV or JSON rows]
  end
  subgraph Ingest
    V[Schema validation<br/>JSON Schema 2020-12<br/>+ DMA master check]
    RJ[(ingest_rejects<br/>reason + raw row)]
  end
  DB[(SQLite<br/>metrics, reports, WOs,<br/>pressure, cases, audit)]
  subgraph Intelligence
    R1[Role 1 Temporal / NRW<br/>own-baseline, artifact, surge]
    R2[Role 2 Hydraulic<br/>pressure, feed freshness, WO age]
    R3[Role 3 Citizen reports<br/>dedup, burst, landmark to DMA]
    R4[Role 4 Impact<br/>critical sites, population, SLA, crews]
  end
  F[Fusion policy<br/>conflict rules, confidence caps,<br/>review_required, rank freeze]
  FB[Fallback ranker<br/>role / fusion down]
  Q[Ranked queue + cache<br/>factors, evidence, alternatives]
  subgraph App
    API[FastAPI<br/>/queue /dma /cases /audit<br/>/ingest /scenarios /admin]
    UI[Operator UI<br/>queue, map, evidence, cases]
    CS[Case workflow<br/>owner, status, audit]
  end
  subgraph Observability
    M[/metrics Prometheus/]
    L[JSON logs, PII redacted]
    H[/health /ready/]
    G[Grafana dashboard]
  end
  DP --> V
  SC --> V
  UP --> V
  V -->|valid| DB
  V -->|invalid| RJ
  DB --> R1 & R2 & R3 & R4
  R1 & R2 & R3 & R4 --> F --> Q
  F -. error / switched off .-> FB --> Q
  Q --> API --> UI
  UI --> CS --> DB
  API --> M --> G
  API --> L
  API --> H
```

## Components and owners
| Stage | Where | Owner |
|---|---|---|
| Ingest + schema validation, 28-day history, scenario replay | `app/ingest` (called directly by the API) | A |
| Roles 1-2 | `app/roles/temporal`, `app/roles/hydraulic` | A |
| Roles 3-4, fusion | `app/roles/reports`, `app/ranking`, `app/fusion` | B |
| Fallback ranker + policy (safety net when fusion fails or is switched off) | `app/api/fallback_ranker.py` | C |
| API, queue cache, resilience switches | `app/api/` | C |
| Cases + audit | `app/cases/` | C |
| Operator UI | `app/ui/` | C |
| Deploy + observability | `Dockerfile`, `docker-compose.yml`, `deploy/`, `.github/` | C |

## One database, one ingest path, one fusion
All three workstreams use the **same SQLite layout, defined in `app/db.py`** (owner: C). `app/ingest/db.py` (A) adds
`validation_labels` (ground-truth tags live only there, never in the metrics table), `report_history`, and compatibility
views (`citizen_reports`, `landmark_gazetteer`) for code written against A's first layout. `app/db.py` also keeps two
compatibility aids for B's code: `dma_master.boundary_geojson` (filled from `dma_boundaries` by triggers, migrated on
startup for old databases) and a read-only `data_clock` view over `app_state`.

`app/api/pipeline.py` calls A's `load_baseline`, `ingest_rows` and `replay_scenario` directly, and B's
`app.fusion.build_queue(conn, as_of, disabled_roles)` for the queue. If fusion raises, or is switched off, the API serves
the fallback ranker with `review_required` on every item. `GET /version` shows the active components. Writers call
`app.db.bump_data_version(conn)` so the queue cache refreshes.

> A database created before the 28-day history existed has too-short baselines. `GET /ready` shows
> `history_rows_generated` and a `warning`; fix with Reset (`POST /admin/reset` or `python run.py reset`).

## Data flow rules
1. **Data clock, not wall clock.** The Data_Pack is from Dec 2025. `app_state.as_of` advances with ingested data and scenario replays; freshness (live / stale / offline) is judged against it.
2. **Original rows are never changed.** Every metric row has `source` (`original`, `generated`, `scenario_X`, `overlay_flags`). Scenario C keeps the last known readings and their original `observed_at`, and adds a flags-only row.
3. **`ground_truth_tag` is stored but never read** by roles, fusion or the API (offline validation only).
4. **Rank freeze:** while a DMA's feed is stale/offline, its priority score is held at the last live value (`rank_snapshot`) and the UI shows the freeze time.
5. **No auto-dispatch.** Cases are opened and owned by a person; the platform only suggests a crew (with capacity check) and next step.

## Degradation ladder (what the operator sees)
| Failure | Behaviour |
|---|---|
| Invalid rows | rejected, stored in `ingest_rejects` with reason, visible in *Data & ingest* |
| Stale / offline pressure feed | per-DMA confidence cap (stale 50%, offline 30%), `review_required`, rank frozen, banner |
| One role down | remaining roles fused with re-normalised weights, role shown struck-through, confidence lowered, review required |
| Fusion/model error or switched off | automatic fallback ranker, every item review-required, banner turns red |
| Database problem | queue served from last cached snapshot (memory + file), banner, all write actions return 503 and buttons disable |

## Observability
Prometheus metrics at `/metrics`: `http_requests_total`, `http_request_duration_seconds`, `ingest_rows_total{kind,result}`, `queue_build_seconds{ranker}`, `queue_cache_total`, `fusion_fallback_total`, `case_transitions_total`, `scenario_replays_total`, `degraded_dmas`, `review_required_items`, `roles_down`, `db_readonly_mode`. Logs are one JSON object per line on stdout; citizen text, coordinates, phone numbers and emails are redacted (`app/api/observability.py`). Fusion and case events are logged (`queue_built`, `case_created`, `case_transition`, `resilience_changed`, `fusion_failed`).
