# NRW Command - Water Loss & Leak Prioritization Platform

NeuraHack 2026. A decision-support app for a water-utility control room: it ranks **where a crew should check first**, shows the evidence and how confident it is, and stays honest when data is stale or a model fails. All data is synthetic. It never dispatches crews, changes billing or controls valves; a person opens and owns every case.

## Run it (one command)

Prerequisite: [Docker](https://docs.docker.com/get-docker/) with Compose v2. Works the same on Windows, macOS and Linux.

```bash
docker compose up --build
```
Then open **http://localhost:8000** (operator UI). The `Data_Pack/` baseline loads automatically on first start.

| What | URL |
|---|---|
| Operator UI | http://localhost:8000/ |
| API docs (Swagger) | http://localhost:8000/docs |
| Health / readiness | http://localhost:8000/health , http://localhost:8000/ready |
| Prometheus metrics | http://localhost:8000/metrics |
| Prometheus UI | http://localhost:9090 |
| Grafana (optional) | `docker compose --profile grafana up --build` then http://localhost:3000 |

**Confirm it works:**
```bash
curl -fsS http://localhost:8000/health     # {"status":"ok",...}
curl -fsS http://localhost:8000/ready      # baseline_loaded: true, dma_count: 8
```
Stop with `Ctrl+C` / `docker compose down` (add `-v` to also delete the database volume).

### Without Docker
Python 3.11+ (developed on 3.13):
```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt        # Windows: .venv\Scripts\python
.venv/bin/python run.py                                    # http://127.0.0.1:8000
```
`python run.py --reset` wipes the database and reloads the baseline. Settings come from environment variables or a `.env` file (see `.env.example`): `DATA_DIR`, `DB_PATH`, `HOST`, `PORT`, `LOG_LEVEL`, `WEB_CONCURRENCY` (worker processes, default one per CPU core, max 8). No secrets are needed.

## Loading the Data_Pack
The eight baseline files in `Data_Pack/samples/` load automatically at startup (`AUTOLOAD_BASELINE=1`), each validated against `Data_Pack/schemas/`. `samples/invalid_ingest.csv` is run through the same validator on purpose: all 6 rows are rejected and logged (see *Data & ingest* in the UI, or `GET /ingest/rejects`). To reload from scratch: UI **Reset** button, `POST /admin/reset`, or `python run.py --reset`.

Ingest more data at any time: `POST /ingest/{dma_metrics|citizen_reports|work_orders|pressure_events|critical_sites|crews}` with a CSV upload (multipart field `file`) or JSON `{"rows": [...]}`.

## Map
The *DMA Map* page is a live street map (Leaflet bundled in `app/ui/vendor/`, tiles from OpenStreetMap, so it needs internet for the street layer). Offline it still zooms and pans with all pins; the Overview map is fully offline.

## Scenarios
Replay from the UI (buttons **A-E** top right), the API, or the CLI:
```bash
curl -X POST http://localhost:8000/scenarios/B/replay      # report flood, flat metrics
curl -X POST http://localhost:8000/scenarios/C/replay      # stale / offline pressure feed
python run.py replay B                                     # CLI against the local DB (no Docker)
```
| ID | What happens | Expected result in the UI |
|---|---|---|
| A | JTR-002 billing spike | billing artifact: leak signal suppressed, meter-audit next step |
| B | 10 posts about DHN-003, metrics flat | **verification first**, low confidence, `review required`, dedup 10 posts to 6 unique |
| C | GUL-014 stale, MDP-007 offline | red/amber banner, confidence capped (50% / 30%), **rank frozen** with timestamp |
| D | MDP-007 leak plus heat surge | multi-cause narrative |
| E | WO-8831 closed, GUL-014 normalises | case auto-closed with audit, rank drops |

## Demo walk-through (about 3 minutes)
1. **Reset**, then show the queue: GUL-014 first, with ranking factors, evidence, alternatives considered, and what humans still decide.
2. **B:** DHN-003 jumps up but is labelled *report cluster - verify first*, low confidence, review required; the burst warning says repetition is not evidence.
3. **C:** banner appears, GUL/MDP confidence capped, ranks frozen at the last live time.
4. **Open a case** on GUL-014 (owner = you, send to CREW-N1) and walk it: acknowledge, start, escalate (reason required), resolve, close. *Audit* tab shows who/when/why; **Export CSV**.
5. **Demo & resilience** tab: switch off a role, switch fusion off (fallback ranker), or simulate a database problem (cached read-only snapshot, actions disabled).

## Deploy online (Render, free tier)

The repo has a `render.yaml` blueprint and a Dockerfile that honours the host's `PORT`.

1. Sign in at render.com with GitHub, then **New > Blueprint** and pick this repo (or **New > Web Service**, runtime **Docker**, health check path `/health`).
2. Branch: `main` (the blueprint says so; use `b/integrated` before the pull request is merged).
3. Deploy. The link looks like `https://nrw-command.onrender.com` (UI at `/`, API docs at `/docs`).

Things to know:
- Free instances sleep when idle; the first request after a pause takes about a minute. Open the link once before a demo.
- The SQLite database is rebuilt from `Data_Pack` on every start, so cases created online are lost on restart. That is fine for a demo, not for real data.
- There is **no login**: anyone with the link can create cases or call `POST /admin/reset`. Share the link only with the people who need it. Prometheus and Grafana run only with `docker compose` locally; online you get `/metrics`, `/health` and the JSON logs.
- All data is synthetic.

## Tests, load test, CI
```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q                                          # API, cases, scenarios, resilience, redaction
locust -f loadtest/locustfile.py --host http://127.0.0.1:8000 --headless -u 50 -r 10 -t 60s
```
Results and method: [docs/LOAD_TEST.md](docs/LOAD_TEST.md). CI (`.github/workflows/ci.yml`) runs tests on Ubuntu, Windows and macOS and a `docker compose` smoke test.

## More documentation
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - diagram: ingest, roles, fusion, app, monitoring; degradation ladder
- [docs/LOAD_TEST.md](docs/LOAD_TEST.md) - latency and error rate
- `context/` - problem brief, data notes, plan and decisions
- [docs/DATA_NOTE.md](docs/DATA_NOTE.md) - how the 28-day history was generated, assumptions, limits
- Responsible-design note: `docs/RESPONSIBLE_DESIGN.md` (Member B, still to be written)

## Limitations
This is a 7-hour prototype on synthetic data. The roles and fusion rules are transparent but thresholds were set by hand and validated only on the provided scenarios. SQLite with a single worker is sized for a control room, not city-wide traffic. Confidence values are heuristic caps, not calibrated probabilities. Every output is a *suspected* pattern that needs field verification.
