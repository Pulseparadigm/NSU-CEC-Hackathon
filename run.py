"""Cross-platform launcher (Windows / macOS / Linux): `python run.py`

Starts the API + operator UI, loading Data_Pack/samples into SQLite on first start.

  python run.py                     # http://127.0.0.1:8000
  python run.py --reset             # wipe the DB first (clean demo baseline)
  python run.py --host 0.0.0.0 --port 8000
  python run.py replay B            # replay a scenario against the local DB (server may be running)
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def _check_deps() -> None:
    missing = []
    for mod in ("fastapi", "uvicorn", "pydantic", "jsonschema", "prometheus_client"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        print(f"Missing packages: {', '.join(missing)}\n"
              f"Install with:  python -m pip install -r requirements.txt", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    p = argparse.ArgumentParser(description="NRW Command platform launcher")
    p.add_argument("command", nargs="?", default="serve", choices=["serve", "replay", "reset"])
    p.add_argument("scenario", nargs="?", help="scenario id A-E (for replay)")
    p.add_argument("--host", default=None)
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--reset", action="store_true", help="wipe the DB and reload the baseline at start")
    p.add_argument("--reload", action="store_true", help="auto-reload on code change (dev)")
    args = p.parse_args()
    _check_deps()

    from app.config import get_settings
    settings = get_settings()

    if args.command in ("replay", "reset") or args.reset:
        from app.api import pipeline
        from app.db import connect, reset_all
        from app.ingest.db import ensure_schema
        conn = connect(settings.db_path)
        ensure_schema(conn)
        if args.command == "reset" or args.reset:
            reset_all(conn)
            reps = pipeline.load_baseline(conn, settings.data_dir)
            print(f"Baseline loaded: {sum(r.accepted for r in reps)} rows accepted, "
                  f"{sum(r.rejected for r in reps)} rejected (logged)")
        if args.command == "replay":
            if not args.scenario:
                p.error("replay needs a scenario id, e.g. `python run.py replay B`")
            reps = pipeline.replay_scenario(conn, settings.data_dir, args.scenario)
            for r in reps:
                print(f"  {r.kind}: {r.accepted} accepted, {r.rejected} rejected {r.notes or ''}")
            print("Done. The running server picks this up on the next /queue request.")
        conn.close()
        if args.command != "serve":
            return

    import uvicorn
    host = args.host or settings.host
    port = args.port or settings.port
    print(f"NRW Command: open http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}/  "
          f"(health: /health, metrics: /metrics, API docs: /docs)")
    uvicorn.run("app.api.main:app", host=host, port=port, reload=args.reload,
                log_config=None, access_log=False, workers=1)


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
