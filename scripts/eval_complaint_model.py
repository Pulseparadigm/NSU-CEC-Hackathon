"""Score the keyword rules, the fine-tuned MuRIL model, and a hybrid on held-out complaint texts.

Run:  python scripts/eval_complaint_model.py

Test sets
  data/eval/teammate_blind.csv   30 unseen texts (Claude-written for Member A, never used for training): the main number
  data/eval/complaint_eval.csv   63 texts the keyword rules were built on (flatters the rules; shown for reference only)

Hybrid rule (fixed BEFORE looking at any result, so it is not tuned on the test set):
  use the model's label if its probability is >= 0.5, otherwise use the keyword rules.
Label mapping (same as Member A's note): no_water / low_pressure / vague -> supply + subtype;
  waterlogging -> unclear + waterlogging; other -> unclear and not waterlogging.
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.roles.reports import model_classifier  # noqa: E402
from app.roles.reports.lexicon import classify  # noqa: E402

HYBRID_MIN_PROB = 0.5


def rules_label(text: str) -> str:
    c = classify(text)
    if c.kind == "supply":
        return c.subtype if c.subtype in ("no_water", "low_pressure", "vague") else "vague"
    return "waterlogging" if c.subtype == "waterlogging" else "other"


def load(name: str) -> list[dict]:
    with open(ROOT / "data" / "eval" / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def dev_label(r: dict) -> str:
    if r["expected_kind"] == "supply":
        return r["expected_subtype"]
    return "waterlogging" if r["expected_subtype"] == "waterlogging" else "other"


def score(rows: list[dict], gold: list[str], preds: dict[str, list[str]]) -> None:
    for name, p in preds.items():
        ok = [int(a == b) for a, b in zip(p, gold)]
        by_lang: dict[str, list[int]] = defaultdict(list)
        for r, o in zip(rows, ok):
            by_lang[r["language"]].append(o)
        langs = "  ".join(f"{k} {sum(v)}/{len(v)}" for k, v in sorted(by_lang.items()))
        print(f"   {name:<8} {sum(ok):>3}/{len(ok)} = {sum(ok) / len(ok):.0%}   ({langs})")


def run(title: str, rows: list[dict], gold: list[str]) -> list[tuple]:
    texts = [r["text"] for r in rows]
    model = model_classifier.predict_many(texts)
    rules = [rules_label(t) for t in texts]
    mlab = [m[0] for m in model]
    hybrid = [m[0] if m[1] >= HYBRID_MIN_PROB else r for m, r in zip(model, rules)]
    print(f"\n== {title}: {len(rows)} texts")
    score(rows, gold, {"rules": rules, "model": mlab, "hybrid": hybrid})
    return list(zip(texts, gold, rules, mlab, [m[1] for m in model]))


def main() -> None:
    if not model_classifier.available():
        sys.exit("No fine-tuned model found in models/muril_complaints/. Run scripts/train_complaint_model.py first.")
    blind = load("teammate_blind.csv")
    res = run("BLIND TEST (never trained on)", blind, [r["label"] for r in blind])
    dev = load("complaint_eval.csv")
    run("DEV set (the rules were written from it; reference only)", dev, [dev_label(r) for r in dev])
    print("\nBlind-set mistakes (text | gold | rules | model | model prob):")
    for t, g, r, m, p in res:
        if m != g or r != g:
            print(f"   {t[:60]!r} | {g} | {r}{' X' if r != g else ''} | {m}{' X' if m != g else ''} | {p:.2f}")


if __name__ == "__main__":
    main()
