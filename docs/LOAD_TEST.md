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

### 20,000-user run (`python run.py`, 1 worker, real fusion)
Locust 2.48, 8 client processes on the same laptop, 20,000 users, ramp 500 users/s, 90 s.

| Metric | Result |
|---|---|
| Requests sent | 223,075 |
| Failed | **179,425 (80%)**, all connection errors, none were HTTP 5xx |
| Users with zero failures | up to about 14,000 (about 630-700 req/s served, p50 40 ms) |
| Failures began | at about 14,500-16,000 concurrent users, then rose to about 3,000 failures/s at 20,000 |
| Server afterwards | still healthy (`/health` ok), no crash |

**Verdict: 20,000 simultaneous users is not supported by this setup.** About 14,000 were served cleanly; beyond about 16,000 nearly every new connection failed. The cliff sits close to the 16,383 ephemeral ports macOS gives one client address (`net.inet.ip.portrange` 49152-65535), so the load generator on one machine is a likely cause, but this run cannot separate that from the single server process. To test properly, run the clients on several machines, or add server workers (the resilience switches are in-memory per process and would need to move to shared storage first).

### 20,000 simultaneous dashboards: verified
Two server instances (ports 8000 and 8001, 4 worker processes each, one shared SQLite database, the same shape as two servers behind a load balancer), 10,000 Locust users on each, **20,000 connected at the same time**, ramp 250 users/s per instance, 140-150 s, each user acting every 10-20 s (`LT_WAIT_MIN=10 LT_WAIT_MAX=20`; the operator screen polls `/queue` every 15 s, so this is 20,000 open dashboards).

| Instance | Requests | Failures | req/s | p50 | p95 | p99 | max |
|---|---|---|---|---|---|---|---|
| :8000 (127.0.0.1) | 85,450 | **0** | 610 | 3 ms | 81 ms | 120 ms | 240 ms |
| :8001 (IPv6 loopback) | 85,650 | **0** | 609 | 3 ms | 110 ms | 210 ms | 456 ms |
| **Total** | **171,100** | **0** | about 1,220 | | | | |

How to read this honestly:
- This is 20,000 *connected, mostly idle* users, about 1,200 requests/s in total. It is not 20,000 users each firing a request every second (that would be about 20,000 req/s; the hammering profile of the first runs is still available by leaving `LT_WAIT_*` unset, and was not run at this size).
- Client and servers shared one 10-core laptop, which makes the numbers pessimistic for the server and optimistic for the network (no real network).
- One earlier attempt failed 17% with `Can't assign requested address`: both Locust copies shared the roughly 16,000 client ports macOS gives one source address. The final run put the second half on `::1`, which has its own port pool. Server-side there were no errors in any run.
- One server instance alone, with all 20,000 users on one address, cannot be tested from a single laptop for that reason.
- Writes (cases, ingest) were not part of this run; SQLite serialises them.

### Changes made for 20,000 simultaneous users
The 20,000-user run above was against a single server process. These changes were made in response; **no load test has been run on them yet**, so 20,000 users is a design target, not a measured result.
- **Several worker processes** (`WEB_CONCURRENCY`, default one per CPU core, max 8) instead of one.
- **Shared state between workers:** the resilience switches now live in the database (all workers agree within about 1 s); `/admin/reset` keeps the data version counting up so no worker serves a stale queue; Prometheus metrics are merged across workers.
- **Faster `/queue`:** a valid cached queue is returned as ready-made JSON with no database read and no validation (checked: about 0.5 ms per request with 8 workers on this laptop, single client).
- **Connection capacity:** listen backlog 8192, keep-alive 30 s; the compose file raises the open-file limit to 65,536 and `somaxconn` to 8192.
- **What these changes cannot fix:** a single client machine can only open about 16,000 connections to one server (macOS ephemeral ports). Real users arrive from many addresses, but a test must too: run Locust on several machines, or in distributed mode, to reach 20,000. SQLite still serialises writes (cases, ingest); the 20,000 target assumes mostly reads.
- To verify: `WEB_CONCURRENCY=8 python run.py`, then run Locust from several hosts (see Reproduce).

Raw Locust CSVs are in `docs/loadtest/` (`local_*`, `stress200_*`, `compose_*`, `fusion50_*`, `users20000_*`).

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
