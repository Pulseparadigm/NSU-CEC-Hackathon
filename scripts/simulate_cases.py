"""Check Role 1 (and Role 2 freshness) on simulated cases: `python scripts/simulate_cases.py [--n 140]`.

Member B uses the same cases (app.ingest.simulate) to check and tune the fusion policy.
"""
from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ingest.simulate import case_db, make_cases, split  # noqa: E402
from app.roles import hydraulic, temporal  # noqa: E402

# Role 1 alone cannot see reports, so for report_flood the right Role 1 answer is "normal".
ROLE1_EXPECTED = {"leak": {"suspected_physical_loss"}, "billing_artifact": {"billing_artifact"},
                  "demand_surge": {"demand_surge"}, "multi_cause": {"suspected_loss_with_demand_surge"},
                  "report_flood": {"normal", "watch"}, "leak_stale": {"suspected_physical_loss"},
                  "normal": {"normal", "watch"}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--n", type=int, default=140)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    logging.disable(logging.WARNING)

    tune, holdout = split(make_cases(args.n, args.seed))
    for name, cases in (("tune", tune), ("holdout", holdout)):
        hits, total, confusion = Counter(), Counter(), defaultdict(Counter)
        stale_ok = 0
        for case in cases:
            with case_db(case) as conn:
                t = temporal.assess_dma(conn, case.dma_id, case.as_of)
                total[case.kind] += 1
                hits[case.kind] += t["pattern"] in ROLE1_EXPECTED[case.kind]
                confusion[case.kind][t["pattern"]] += 1
                if case.kind == "leak_stale":
                    h = hydraulic.assess_dma(conn, case.dma_id, case.as_of)
                    stale_ok += t["confidence"] <= 0.5 and h["freshness"] in ("stale", "offline")
        print(f"--- {name}: {len(cases)} cases")
        for kind in total:
            wrong = {p: n for p, n in confusion[kind].items() if p not in ROLE1_EXPECTED[kind]}
            print(f"  {kind:<17} {hits[kind]:>3}/{total[kind]:<3} correct" + (f"   misses: {wrong}" if wrong else ""))
        print(f"  leak_stale with Role 1 confidence <= 0.5 and sensor stale/offline: {stale_ok}/{total['leak_stale']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
