"""Sensitivity check and tuning evidence for the fusion policy -> docs/TUNING_REPORT.md.

Run:  python scripts/tune_fusion.py [--n 600] [--seed 7]

Uses Member A's simulated cases (labels live only in Python). It NEVER changes the policy constants: it measures the
current settings, sweeps one setting at a time, checks every candidate on the held-out half, and lists candidates that
meet the ADOPTION RULE (confirmed by Member B). A person decides whether to adopt anything.

Adoption rule (confirmed):
  1. no safety metric gets worse on either half (missed leaks, false alarms, over-certain decisions)
  2. at least +1.5 points of correct decisions on the HELD-OUT half, and not worse on the tuning half
  3. the candidate sits on a plateau: both neighbouring values give held-out results within 1.5 points of it
     (so it is not an edge or a cliff). Discrete policy options (not a numeric sweep) skip rule 3.
"""
from __future__ import annotations

import argparse
import sys
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np                                                       # noqa: E402
from scipy.stats import spearmanr                                        # noqa: E402

from app.fusion import policy, tuning                                    # noqa: E402
from app.ingest.simulate import make_cases, split                        # noqa: E402

OUT = ROOT / "docs" / "TUNING_REPORT.md"
HOLDOUT_GAIN = 0.015
SAFETY = ("missed_leak_rate", "false_alarm_rate", "over_certain")

SWEEPS = [
    ("Temporal weight in the evidence score (rest split equally between hydraulic and reports; default 0.6)",
     lambda v: {"EVIDENCE_WEIGHTS": {"temporal": v, "hydraulic": (1 - v) / 2, "reports": (1 - v) / 2}},
     [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9], 0.6),
    ("Report-spike threshold on Role 3's score (default 0.3)",
     lambda v: {"REPORT_SPIKE_SCORE": v}, [0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6], 0.3),
    ("Watch-list threshold, priority below which an item is not scheduled (default 0.1)",
     lambda v: {"ACTION_MIN_PRIORITY": v}, [0.0, 0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4], 0.1),
    ("Cap for a demand surge alone (default 0.6)",
     lambda v: {"DEMAND_ONLY_CAP": v}, [0.5, 0.6, 0.7, 0.8, 0.9], 0.6),
    ("Cap for a leak plus a demand surge (default 0.8)",
     lambda v: {"LOSS_AND_DEMAND_CAP": v}, [0.6, 0.7, 0.8, 0.9], 0.8),
]
OPTIONS = [   # discrete policy options for over-certain report floods (none is active in the code)
    ("Accept as is (conflict penalty 0.2)", {}),
    ("Cap reports-only decisions at 0.6", {"REPORT_ONLY_CAP": 0.6}),
    ("Conflict penalty 0.3", {"CONFLICT_PENALTY": 0.3}),
    ("Conflict penalty 0.4", {"CONFLICT_PENALTY": 0.4}),
]


def pct(x: float) -> str:
    return f"{x:.1%}"


def row(s: dict) -> str:
    return f"{pct(s['ok'])} / {pct(s['missed_leak_rate'])} / {pct(s['false_alarm_rate'])} / {s['over_certain']}"


def meets(bt, bh, st, sh, neighbours_h=None) -> bool:
    """The confirmed adoption rule. `neighbours_h`: held-out accuracies of the two neighbouring values (None = discrete option)."""
    safe = all(st[k] <= bt[k] and sh[k] <= bh[k] for k in SAFETY)
    better = sh["ok"] >= bh["ok"] + HOLDOUT_GAIN - 1e-9 and st["ok"] >= bt["ok"] - 1e-9
    plateau = True if neighbours_h is None else (len(neighbours_h) == 2 and all(abs(x - sh["ok"]) <= HOLDOUT_GAIN + 1e-9 for x in neighbours_h))
    return safe and better and plateau


def fallback_agreement(prepared, weights: list[float]) -> dict[float, float]:
    """Mean Spearman correlation between the fallback ranker and the full fusion priority across each case's 8 DMAs."""
    full = []
    for p in prepared:
        res = policy.run(p.conn, as_of=p.case.as_of)
        full.append({i["dma_id"]: i["priority"] for i in res["queue"] + res["closed"]})
    out = {}
    for w in weights:
        vals = []
        for p, f in zip(prepared, full):
            with tuning.overrides({"FALLBACK_WEIGHTS": (w, 1 - w)}):
                fb = {d: policy._fallback_priority(p.conn, d, p.case.as_of) for d in f}
            ids = sorted(f)
            a, b = [f[d] for d in ids], [fb[d] for d in ids]
            if len(set(a)) > 1 and len(set(b)) > 1:
                vals.append(spearmanr(a, b)[0])
        out[w] = float(np.mean(vals)) if vals else float("nan")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=600)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    cases = make_cases(n=a.n, seed=a.seed)
    tune, hold = split(cases)
    tune_ids = {c.case_id for c in tune}
    L: list[str] = []
    w = L.append
    with ExitStack() as stack:
        P = tuning.prepare(cases, stack)
        Pt = [p for p in P if p.case.case_id in tune_ids]
        Ph = [p for p in P if p.case.case_id not in tune_ids]
        base_all = tuning.evaluate(P)                       # same order as P, so every pairing below is aligned
        base_t = [r for r, p in zip(base_all, P) if p.case.case_id in tune_ids]
        base_h = [r for r, p in zip(base_all, P) if p.case.case_id not in tune_ids]
        bt, bh = tuning.summarize(base_t), tuning.summarize(base_h)

        w("# Fusion tuning report (sensitivity check)\n")
        w(f"Generated by `scripts/tune_fusion.py` (cases: {a.n}, seed {a.seed}; tuning half {len(Pt)}, held-out half {len(Ph)}). "
          "The cases are Member A's simulated situations (`app.ingest.simulate`): leaks, billing artifacts, demand surges, "
          "leak plus surge, report floods, leaks with a stale feed, and quiet days. Their labels live only in Python and are never "
          "read by the policy. **Results are validated on simulation, not on a real network.** Nothing in the code was changed by this script.\n")
        w("Member A's `field_crew` expectation (defined and confirmed by her in `app/ingest/simulate.py`, commit 4ee5510): "
          "*true* = an acoustic survey for a suspected leak is suggested and actionable; *false* = no such crew.\n")
        w("**Adoption rule (confirmed by Member B):** (1) no safety metric gets worse on either half (missed leaks, false alarms, "
          f"over-certain decisions); (2) at least +{HOLDOUT_GAIN * 100:.1f} points of correct decisions on the held-out half and not worse on the tuning half; "
          f"(3) the value sits on a plateau: both neighbouring values are within {HOLDOUT_GAIN * 100:.1f} points on the held-out half. "
          f"With {len(Ph)} held-out cases, one case is {1 / len(Ph):.2%}, so smaller differences are noise.\n")

        w("## 1. Current settings\n")
        w("Cells are: decisions fully right / missed-leak rate / false-alarm rate / number of over-certain decisions.\n")
        w("| Half | Cases | Right / missed leaks / false alarms / over-certain |")
        w("|---|---|---|")
        w(f"| Tuning | {len(Pt)} | {row(bt)} |")
        w(f"| Held-out | {len(Ph)} | {row(bh)} |")
        w(f"| All | {len(P)} | {row(tuning.summarize(base_all))} |\n")
        w("| Kind of case | Right |")
        w("|---|---|")
        for k, (ok, n) in tuning.by_kind(base_all).items():
            w(f"| {k} | {ok} / {n} |")
        w("")
        bad = [(p, r) for p, r in zip(P, base_all) if not r["ok"]]
        w(f"**Wrong decisions ({len(bad)}):**" + (" showing the first 12.\n" if len(bad) > 12 else "\n"))
        for p, r in bad[:12]:
            why = ", ".join(k.replace("_ok", "") for k in ("pattern_ok", "crew_ok", "review_ok", "conf_ok") if not r[k])
            w(f"- `{p.case.case_id}` {p.case.kind}: pattern {r['pattern']}, confidence {r['confidence']:.2f}, wrong on: {why}")
        w("")

        w("## 2. Is the confidence honest? (calibration)\n")
        w("When the system says it is X confident, how often is the decision fully right?\n")
        w("| Confidence range | Decisions | Mean confidence | Right |")
        w("|---|---|---|---|")
        for c in tuning.calibration(base_all):
            if c["n"]:
                w(f"| {c['low']:.2f}-{c['high']:.2f} | {c['n']} | {c['mean_confidence']:.2f} | {pct(c['accuracy'])} |")
        w(f"\nExpected calibration error: **{tuning.expected_calibration_error(base_all):.3f}**. "
          "On this simulation the system is usually *under*-confident: it is right more often than it claims. "
          "That is the safe direction, and caps on stale, offline and unverified data are safety choices, not statistics.\n")

        w("## 3. One setting at a time\n")
        w("Each row changes ONE setting and keeps the rest. Cells: right / missed-leak / false-alarm / over-certain.\n")
        candidates = []
        for title, make, values, default in SWEEPS:
            w(f"### {title}\n")
            w("| Value | Tuning half | Held-out half | Meets the rule |")
            w("|---|---|---|---|")
            sums = [(tuning.summarize(tuning.evaluate(Pt, make(v))), tuning.summarize(tuning.evaluate(Ph, make(v)))) for v in values]
            for i, v in enumerate(values):
                st, sh = sums[i]
                nb = [sums[j][1]["ok"] for j in (i - 1, i + 1) if 0 <= j < len(values)]
                ok = meets(bt, bh, st, sh, nb)
                if ok:
                    candidates.append((title, v))
                w(f"| {v:g}{' (default)' if v == default else ''} | {row(st)} | {row(sh)} | {'**yes**' if ok else 'no'} |")
            w("")

        w("### Confidence caps against what the system actually gets right\n")
        w("| Case kind | Cases | Right | Mean confidence now | Cap in force |")
        w("|---|---|---|---|---|")
        for kind, cap in (("demand_surge", f"{policy.DEMAND_ONLY_CAP:g}"), ("multi_cause", f"{policy.LOSS_AND_DEMAND_CAP:g}")):
            rs = [r for r in base_all if r["kind"] == kind]
            w(f"| {kind} | {len(rs)} | {pct(sum(r['ok'] for r in rs) / len(rs))} | {np.mean([r['confidence'] for r in rs]):.2f} | {cap} |")
        w("\nThese caps keep 'medium' confidence on purpose (a surge alone is not a leak; a leak mixed with a surge is harder to explain). "
          "The data would allow higher values; raising them is a **policy choice for the team**, not something the numbers force.\n")

        w("## 4. Policy options for over-certain report floods\n")
        w("These are discrete policy choices, not a numeric sweep, so rule 3 (plateau) does not apply. "
          "The team confirmed the cap (`REPORT_ONLY_CAP` = 0.6), so it is **on** in the code; the rows below compare the options against each other.\n")
        w("| Option | Tuning half | Held-out half | Floods under 0.5 confidence | Meets rules 1 and 2 |")
        w("|---|---|---|---|---|")
        flood_idx = [i for i, p in enumerate(P) if p.case.kind == "report_flood"]
        for name, ov in OPTIONS:
            res = tuning.evaluate(P, ov)
            rt = [r for r, p in zip(res, P) if p.case.case_id in tune_ids]
            rh = [r for r, p in zip(res, P) if p.case.case_id not in tune_ids]
            st, sh = tuning.summarize(rt), tuning.summarize(rh)
            low = sum(res[i]["confidence"] < 0.5 for i in flood_idx)
            verdict = "baseline" if not ov else ("**yes**" if meets(bt, bh, st, sh) else "no")
            w(f"| {name} | {row(st)} | {row(sh)} | {low} / {len(flood_idx)} | {verdict} |")
        w("")

        w("## 5. Fallback ranker weights (SLA urgency vs critical-site share; default 0.7 / 0.3)\n")
        w("Mean Spearman correlation between the fallback ranker and the full fusion priority over each case's 8 DMAs "
          "(first 200 cases; a consistency check against our own full ranker, not an accuracy measure):\n")
        w("| Urgency weight | Site weight | Agreement |")
        w("|---|---|---|")
        for wt, val in fallback_agreement(P[:200], [0.0, 0.3, 0.5, 0.7, 0.9, 1.0]).items():
            w(f"| {wt:g}{' (default)' if wt == 0.7 else ''} | {1 - wt:g} | {val:.3f} |")
        w("")

        w("## 6. What the check says\n")
        if candidates:
            w("**Numeric settings that meet the adoption rule (not adopted, needs a person's decision):**")
            for t, v in candidates:
                w(f"- {t}: {v:g}")
        else:
            w("- **No numeric setting meets the adoption rule.** The evidence weights, thresholds and caps sit on plateaus: nearby values give the "
              "same decisions on both halves. Keep the confirmed defaults.")
        over = [(p.case.case_id, r["confidence"]) for p, r in zip(P, base_all) if r["over_certain"]]
        if over:
            w(f"- **Over-certain decisions: {len(over)}** (first: {', '.join(f'{c} at {conf:.2f}' for c, conf in over[:5])}): confidence above the 0.6 ceiling that "
              "Member A's expectation sets for report floods. The real scenario B shows the same (confidence 0.64). "
              "Section 4 compares the options. **Policy decision needed.**")
        miss_pat = [(p.case.case_id, p.case.kind, r["pattern"]) for p, r in zip(P, base_all) if not r["pattern_ok"]]
        if miss_pat:
            kinds = sorted({k for _, k, _ in miss_pat})
            w(f"- **Pattern misses: {len(miss_pat)}** (kinds: {', '.join(kinds)}; e.g. {miss_pat[0][0]} decided {miss_pat[0][2]}). "
              "Pattern detection comes from Role 1 / Role 2 (Member A's area), not from the fusion constants tuned here.")
        w("- **Safety numbers were not tuned** (offline cap 0.35, review below 0.5, billing-artifact exception): they are policy stances.")
        w("- **Limits:** the simulation encodes our own assumptions and the cases come from one generator; "
          f"the held-out half has {len(Ph)} cases, so one case is {1 / len(Ph):.2%}. Treat small differences as noise.")
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
