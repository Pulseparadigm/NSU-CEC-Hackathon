# Load test report

**Path tested:** the prioritization API behind the operator screen, `GET /queue` (ranked queue with factors, evidence and confidence), plus the drill-down and housekeeping calls an operator screen makes.
**Tool:** [Locust](https://locust.io) 2.48, script `loadtest/locustfile.py`.
**Traffic mix per simulated operator:** `/queue` 8, `/dma/{id}` 3, `/cases` 1, `/health` 1 (weights), think time 0.5-1.5 s.
**Success criterion:** HTTP 200 and, for `/queue`, all 8 DMAs present in the body.

## Environment
| | |
|---|---|
| Machine | Apple M4, 10 cores, macOS (dev laptop; client and server on the same machine, so numbers are optimistic vs. a real network) |
| Server | `python run.py` (1 uvicorn worker, SQLite WAL) and, separately, the `api` container from `docker compose` |
| State | Baseline + scenarios B and C replayed first, so the queue is in degraded mode (the harder case) |

## Results (latency in ms)
| Run | Users | Duration | Requests | Failures | req/s | p50 | p95 | p99 | max |
|---|---|---|---|---|---|---|---|---|---|
| Local, modest | 50 | 60 s | 2,920 | **0 (0.00%)** | 48.8 | 5 | 9 | 16 | 30 |
| Local, stress | 200 | 60 s | 11,663 | **0 (0.00%)** | 194.9 | 2 | 6 | 27 | 45 |
| Docker compose (`loadtest` profile) | 30 | 20 s | 545 | **0 (0.00%)** | 28.6 | 5 | 14 | 29 | 36 |
| **Docker, real fusion (A + B merged)** | 50 | 60 s | 2,869 | **0 (0.00%)** | 48.1 | 7 | 13 | 32 | 51 |

`GET /queue` alone (the prioritization path):

| Run | Requests | req/s | p50 | p95 | p99 |
|---|---|---|---|---|---|
| Local, 50 users | 1,819 | 30.4 | 5 ms | 8 ms | 15 ms |
| Local, 200 users | 7,218 | 120.6 | 2 ms | 5 ms | 26 ms |
| Docker, 30 users | 359 | 18.9 | 5 ms | 13 ms | 21 ms |
| Docker, real fusion, 50 users | 1,750 | 29.3 | 7 ms | 12 ms | 32 ms |

Raw Locust CSVs are in `docs/loadtest/` (`local_*`, `stress200_*`, `compose_*`, `fusion50_*`).

## Reading these numbers honestly
- **The queue is cached.** The ranked queue is rebuilt only when data changes (ingest, scenario replay, case action, resilience switch) and otherwise served from memory. In the first run 2,463 of 2,466 queue lookups were cache hits. The numbers above therefore mostly show the cost of HTTP + JSON serialisation, not of ranking.
- **Cold path:** the first runs (rows 1-3) used the built-in ranker, which builds the queue in about 1 ms. The last row uses the real roles and fusion (A + B). A cold build with them takes about 8-27 ms per request when the process is warm and about 0.25 s on average over the first three builds after start-up (0.75 s total, the first one is the slowest). The cache hides this: 2,413 of 2,422 queue lookups in the fusion run were hits.
- **Not tested:** write-heavy load (ingest, case transitions), more than one worker process, a real network, datasets larger than 8 DMAs. SQLite serialises writers; this prototype is sized for a control room (tens of operators), not thousands of users.
- **Single run each**; no confidence intervals. Differences of a few ms between runs are noise.

## Reproduce
```bash
# 1. start the server (either way)
python run.py                      # or: docker compose up --build
# 2. headless run, 50 users for 60 s
locust -f loadtest/locustfile.py --host http://127.0.0.1:8000 --headless \
       -u 50 -r 10 -t 60s --csv docs/loadtest/local --only-summary
# inside compose instead:
docker compose --profile loadtest run --rm loadtest      # LT_USERS, LT_TIME to override
```
While it runs, watch `http://localhost:9090` (Prometheus) or `docker compose --profile grafana up` and open the *NRW Command - API & pipeline* dashboard on `http://localhost:3000` (request rate, `/queue` p50/p95, 5xx rate, ingest rejects, degraded DMAs).
