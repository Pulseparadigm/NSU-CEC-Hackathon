"""`python -m app.ingest [--db PATH] [--keep]` - rebuild the DB from the baseline Data_Pack and print a summary."""
from __future__ import annotations

import argparse
import sys

from . import connect, load_baseline, reset
from . import paths


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=None, help="SQLite file (default: DB_PATH env or data/neurahack.db)")
    ap.add_argument("--keep", action="store_true", help="do not wipe existing data first")
    args = ap.parse_args(argv)

    conn = connect(args.db)
    if not args.keep:
        reset(conn)
    results = load_baseline(conn)
    print(f"DB: {args.db or paths.db_path()}")
    for name, res in results.items():
        print(f"  {name:<24} {res.kind:<20} accepted={res.accepted:<3} rejected={res.rejected}")
        for rej in res.rejects:
            print(f"      row {rej['row_number']}: " + "; ".join(rej["reasons"]))
    total = conn.execute("SELECT COUNT(*) FROM ingest_rejects").fetchone()[0]
    print(f"ingest_rejects rows: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
