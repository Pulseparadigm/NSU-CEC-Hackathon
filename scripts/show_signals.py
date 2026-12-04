"""Print Role 1 (temporal) and Role 2 (hydraulic) output for every DMA.

  python scripts/show_signals.py                 # baseline
  python scripts/show_signals.py --scenario C    # after replaying scenario C on a fresh in-memory DB
  python scripts/show_signals.py --db data/neurahack.db --evidence
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ingest import connect, rebuild  # noqa: E402
from app.roles import hydraulic, temporal  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", help="read an existing DB instead of building a fresh in-memory one")
    ap.add_argument("--scenario", nargs="*", default=[], metavar="ID")
    ap.add_argument("--as-of", help="override the data clock (UTC ISO time)")
    ap.add_argument("--evidence", action="store_true", help="print evidence lines")
    args = ap.parse_args(argv)

    if args.db:
        conn = connect(args.db)
    else:
        conn = connect(":memory:")
        rebuild(conn, scenarios=args.scenario)
    as_of = args.as_of or temporal.data_clock(conn)
    hyd = {o["dma_id"]: o for o in hydraulic.run(conn, as_of)}
    print(f"as_of {as_of}")
    print(f"{'DMA':<12} {'role1 pattern':<34} {'score':>5} {'conf':>4} {'fresh':<7} | {'role2':>5} {'conf':>4} {'sensor':<8}")
    for t in temporal.run(conn, as_of):
        h = hyd[t["dma_id"]]
        print(f"{t['dma_id']:<12} {t['pattern']:<34} {t['score']:>5.2f} {t['confidence']:>4.2f} {t['freshness']:<7} | "
              f"{h['score']:>5.2f} {h['confidence']:>4.2f} {h['freshness']:<8}")
        if args.evidence:
            for e in t["evidence"] + h["evidence"]:
                print(f"      - {e['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
