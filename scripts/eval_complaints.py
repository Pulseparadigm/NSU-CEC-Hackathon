"""Score complaint classifiers on data/eval/complaint_eval.csv.

Run:  python scripts/eval_complaints.py            (rules only - no model is used)

`evaluate(predict)` takes any function text -> (kind, subtype), so a model or a hybrid can be scored on the
same labelled set later. The labels are for validation only; they never feed the ranking.
"""
from __future__ import annotations

import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.roles.reports.lexicon import classify  # noqa: E402

EVAL_CSV = ROOT / "data" / "eval" / "complaint_eval.csv"


def load(path: Path = EVAL_CSV) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def rules_predict(text: str) -> tuple[str, str]:
    c = classify(text)
    return c.kind, c.subtype


def evaluate(predict: Callable[[str], tuple[str, str]], rows: list[dict] | None = None) -> dict:
    rows = rows or load()
    kind_ok = sub_ok = 0
    by_lang: dict[str, list[int]] = {}
    errors = []
    for r in rows:
        kind, sub = predict(r["text"])
        k, s = kind == r["expected_kind"], sub == r["expected_subtype"]
        kind_ok += k
        sub_ok += s
        by_lang.setdefault(r["language"], []).append(int(s))
        if not s:
            errors.append((r["id"], r["text"], r["expected_subtype"], sub))
    n = len(rows)
    return {"n": n, "kind_accuracy": kind_ok / n, "subtype_accuracy": sub_ok / n,
            "by_language": {k: (sum(v) / len(v), len(v)) for k, v in by_lang.items()}, "errors": errors}


def report(name: str, res: dict) -> None:
    print(f"\n== {name}: {res['n']} labelled texts")
    print(f"   kind (supply vs unclear) accuracy : {res['kind_accuracy']:.0%}")
    print(f"   subtype accuracy                  : {res['subtype_accuracy']:.0%}")
    for lang, (acc, n) in sorted(res["by_language"].items()):
        print(f"   {lang:<9} subtype accuracy {acc:.0%} ({n} texts)")
    for e in res["errors"]:
        print(f"   miss {e[0]}: {e[1]!r}  expected {e[2]}, got {e[3]}")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    rows = load()
    print("labels per subtype:", dict(Counter(r["expected_subtype"] for r in rows)))
    report("rules only", evaluate(rules_predict, rows))
