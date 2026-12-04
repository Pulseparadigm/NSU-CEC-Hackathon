"""Run the holdout self-test on a fresh in-memory DB: `python scripts/holdout_selftest.py`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ingest import connect, rebuild  # noqa: E402
from app.ingest.holdout import run_selftest  # noqa: E402

conn = connect(":memory:")
rebuild(conn)
report = run_selftest(conn)
for r in report["results"]:
    print(f"{r['dma_id']:<12} expected={r['expected']:<20} got={r['pattern']:<26} night_z={r['night_z']:<6} "
          f"score={r['score']:<5} {'PASS' if r['pass'] else 'FAIL'}")
print("self-test", "PASSED" if report["passed"] else "FAILED")
sys.exit(0 if report["passed"] else 1)
