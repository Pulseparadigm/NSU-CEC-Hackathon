"""Build the database from the Data_Pack.

  python -m app.ingest                    wipe, load baseline + 28-day generated history
  python -m app.ingest --scenario B C     ... then replay scenarios B and C
  python -m app.ingest --replay E         replay E on the existing DB (no wipe)
  python -m app.ingest --export-history   also write data/generated/dma_metrics_history.csv
"""
from __future__ import annotations

import argparse
import sys

from . import connect, get_as_of, rebuild, replay
from . import paths
from .history import build_history, export_csv


def _print_rejects(rejects: list[dict]) -> None:
    for rej in rejects:
        print(f"      row {rej['row_number']}: " + "; ".join(rej["reasons"]))


def _print_scenario(s: dict) -> None:
    if s.get("skipped"):
        print(f"  scenario {s['scenario']}: skipped ({s['skipped']})")
        return
    print(f"  scenario {s['scenario']} - {s['title']}  -> as_of {s['as_of']}")
    for name, step in s["steps"].items():
        if "accepted" in step:
            print(f"      {name}: accepted={step['accepted']} rejected={step['rejected']}")
            _print_rejects(step["rejects"])
        else:
            print(f"      {name}: " + ", ".join(f"{k}={v}" for k, v in step.items() if k != "rejects"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="SQLite file (default: DB_PATH env or data/neurahack.db)")
    ap.add_argument("--no-history", action="store_true", help="skip the generated 28-day history")
    ap.add_argument("--scenario", nargs="*", default=[], metavar="ID", help="scenarios to replay after a clean build")
    ap.add_argument("--replay", nargs="+", metavar="ID", help="replay scenarios on the existing DB (no rebuild)")
    ap.add_argument("--export-history", action="store_true", help="write the generated history to data/generated/")
    args = ap.parse_args(argv)

    conn = connect(args.db)
    print(f"DB: {args.db or paths.db_path()}")
    if args.replay:
        for sid in args.replay:
            _print_scenario(replay(conn, sid))
        print(f"as_of: {get_as_of(conn)}")
        return 0

    summary = rebuild(conn, history=not args.no_history, scenarios=args.scenario)
    for name, res in summary["baseline"].items():
        print(f"  {name:<24} {res['kind']:<20} accepted={res['accepted']:<3} rejected={res['rejected']}")
        _print_rejects(res["rejects"])
    if "history" in summary:
        h = summary["history"]
        print(f"  generated history        dma_metrics          accepted={h['accepted']:<3} rejected={h['rejected']}")
    for s in summary["scenarios"]:
        _print_scenario(s)
    print(f"ingest_rejects rows: {conn.execute('SELECT COUNT(*) FROM ingest_rejects').fetchone()[0]}")
    print(f"as_of: {summary['as_of']}")
    if args.export_history:
        out = export_csv(build_history(conn), paths.ROOT / "data" / "generated" / "dma_metrics_history.csv")
        print(f"history CSV: {out.relative_to(paths.ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
