"""Build the shared database from the Data_Pack (same DB file as the API: DB_PATH, default data/platform.db).

  python -m app.ingest                    wipe, load baseline + 28-day generated history
  python -m app.ingest --scenario B C     ... then replay scenarios B and C
  python -m app.ingest --replay E         replay E on the existing DB (no wipe)
  python -m app.ingest --export-history   also write data/generated/dma_metrics_history.csv
"""
from __future__ import annotations

import argparse
import sys

import logging

from . import connect, get_as_of, rebuild, replay
from . import paths
from .history import build_history, export_csv


def _print_report(r, indent: str = "  ") -> None:
    print(f"{indent}{r.kind:<22} source={r.source:<15} accepted={r.accepted:<4} rejected={r.rejected}")
    for rej in r.rejects:
        print(f"{indent}    row {rej.row_number}: {rej.reason}")
    for note in r.notes:
        print(f"{indent}    {note}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="SQLite file (default: DB_PATH env or data/platform.db)")
    ap.add_argument("--no-history", action="store_true", help="skip the generated 28-day history")
    ap.add_argument("--scenario", nargs="*", default=[], metavar="ID", help="scenarios to replay after a clean build")
    ap.add_argument("--replay", nargs="+", metavar="ID", help="replay scenarios on the existing DB (no rebuild)")
    ap.add_argument("--export-history", action="store_true", help="write the generated history to data/generated/")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.ERROR)  # rejects are printed below; keep the console clean

    conn = connect(args.db)
    print(f"DB: {args.db or paths.db_path()}")
    if args.replay:
        for sid in args.replay:
            print(f"scenario {sid.upper()}")
            for r in replay(conn, sid):
                _print_report(r)
        print(f"as_of: {get_as_of(conn)}")
        return 0

    summary = rebuild(conn, history=not args.no_history, scenarios=args.scenario)
    for r in summary["baseline"]:
        _print_report(r)
    for sid, reps in summary["scenarios"].items():
        print(f"scenario {sid}")
        for r in reps:
            _print_report(r)
    print(f"ingest_rejects rows: {conn.execute('SELECT COUNT(*) FROM ingest_rejects').fetchone()[0]}")
    print(f"as_of: {summary['as_of']}")
    if args.export_history:
        out = export_csv(build_history(conn), paths.ROOT / "data" / "generated" / "dma_metrics_history.csv")
        print(f"history CSV: {out.relative_to(paths.ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
