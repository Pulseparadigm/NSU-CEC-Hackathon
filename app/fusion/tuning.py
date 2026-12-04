"""Tuning harness for the fusion policy (Member B).

Runs the fusion policy on Member A's simulated cases (app.ingest.simulate) and measures how good its decisions are,
for the CURRENT constants and for alternatives. It never changes the code's constants permanently and never reads
ground truth: a case's label lives only in the Python `Case` object (its `kind` / `expected`).

How it works
  1. prepare(): build each case's database ONCE and compute the four roles ONCE (they do not depend on the fusion constants).
  2. decide(): re-run only the fusion decision for the case's DMA with temporary constant overrides (about 1 ms each).
  3. judge(): compare the decision with what a good decision looks like for that kind of case (EXPECTED in simulate.py).

Interpretation of A's `field_crew` expectation (not defined in her code; confirm with Member A):
  field_crew True  = a crew should be sent to look for a leak (acoustic survey suggested and actionable)
  field_crew False = no such crew (billing artifact, demand surge, report flood -> verification first, quiet day)

Honest limits: the truth is our own simulation, so results are "validated on simulation", not on a real network.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

from app.ingest.simulate import Case, case_db

from . import adapter, policy

LEAK_KINDS = {"leak", "multi_cause", "leak_stale"}
OVERRIDABLE = {"EVIDENCE_WEIGHTS", "REPORT_SPIKE_SCORE", "DEMAND_ONLY_CAP", "LOSS_AND_DEMAND_CAP", "ACTION_MIN_PRIORITY",
               "STALE_CAP", "OFFLINE_CAP", "FALLBACK_WEIGHTS", "REPORT_ONLY_CAP", "CONFLICT_PENALTY"}


@dataclass
class Prepared:
    case: Case
    conn: Any
    dma: dict
    roles: dict[str, dict | None]
    global_status: str | None


@contextmanager
def overrides(values: dict[str, Any] | None) -> Iterator[None]:
    """Temporarily set policy constants (restored afterwards, also on error)."""
    values = values or {}
    bad = set(values) - OVERRIDABLE
    if bad:
        raise ValueError(f"cannot override {sorted(bad)}")
    saved = {k: (dict(getattr(policy, k)) if isinstance(getattr(policy, k), dict) else getattr(policy, k)) for k in values}
    try:
        for k, v in values.items():
            if isinstance(getattr(policy, k), dict):
                getattr(policy, k).update(v)
            else:
                setattr(policy, k, v)
        yield
    finally:
        for k, v in saved.items():
            if isinstance(v, dict):
                getattr(policy, k).clear()
                getattr(policy, k).update(v)
            else:
                setattr(policy, k, v)


def prepare(cases: list[Case], stack: ExitStack) -> list[Prepared]:
    """Build every case database once (kept open until `stack` closes) and compute the roles once."""
    from app.ingest.db import get_state
    out = []
    for case in cases:
        conn = stack.enter_context(case_db(case))
        outputs, _status = policy._call_roles(conn, case.as_of, set())
        row = conn.execute("SELECT dma_id, name FROM dma_master WHERE dma_id = ?", (case.dma_id,)).fetchone()
        roles = {n: outputs[n].get(case.dma_id) for n in policy.ROLE_NAMES}
        out.append(Prepared(case, conn, dict(row), roles, get_state(conn, "global_ingest_status")))
    return out


def decide(p: Prepared, values: dict[str, Any] | None = None) -> dict[str, Any]:
    """Fusion decision for the case's DMA under temporary constants."""
    with overrides(values):
        return policy.decide_dma(p.conn, p.dma, p.roles, p.case.as_of, p.global_status, snapshots={})


def judge(case: Case, item: dict[str, Any]) -> dict[str, Any]:
    """Compare one decision with what a good decision looks like for this kind of case."""
    exp = case.expected
    pattern = adapter.PATTERN_MAP.get(item["pattern"], item["pattern"])
    crew = bool(item["actionable"]) and item["next_step"]["job"] == "acoustic_survey"
    pattern_ok = pattern in exp["patterns"] or item["pattern"] in exp["patterns"]
    crew_ok = crew == exp["field_crew"]
    review_ok = True if exp["review_required"] is None else item["review_required"] == exp["review_required"]
    conf_ok = True if exp["max_confidence"] is None else item["confidence"] <= exp["max_confidence"] + 1e-9
    leak = case.kind in LEAK_KINDS
    return {"kind": case.kind, "pattern": pattern, "pattern_ok": pattern_ok, "crew": crew, "crew_ok": crew_ok,
            "review_ok": review_ok, "conf_ok": conf_ok, "ok": pattern_ok and crew_ok and review_ok and conf_ok,
            "missed_leak": leak and not crew, "false_alarm": (not leak) and crew, "over_certain": not conf_ok,
            "confidence": item["confidence"], "priority": item["priority"]}


def evaluate(prepared: list[Prepared], values: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return [judge(p.case, decide(p, values)) for p in prepared]


def summarize(results: list[dict[str, Any]]) -> dict[str, float]:
    n = len(results) or 1
    leaks = [r for r in results if r["kind"] in LEAK_KINDS]
    quiet = [r for r in results if r["kind"] not in LEAK_KINDS]
    return {"n": len(results), "ok": sum(r["ok"] for r in results) / n,
            "pattern_ok": sum(r["pattern_ok"] for r in results) / n,
            "missed_leak_rate": (sum(r["missed_leak"] for r in leaks) / len(leaks)) if leaks else 0.0,
            "false_alarm_rate": (sum(r["false_alarm"] for r in quiet) / len(quiet)) if quiet else 0.0,
            "over_certain": sum(r["over_certain"] for r in results)}


def by_kind(results: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    out: dict[str, list[int]] = {}
    for r in results:
        out.setdefault(r["kind"], [0, 0])
        out[r["kind"]][0] += int(r["ok"])
        out[r["kind"]][1] += 1
    return {k: (v[0], v[1]) for k, v in out.items()}


def calibration(results: list[dict[str, Any]], edges=(0.0, 0.5, 0.7, 0.85, 1.01)) -> list[dict[str, float]]:
    """How often is a decision right when the system says it is X confident?"""
    rows = []
    for lo, hi in zip(edges, edges[1:]):
        grp = [r for r in results if lo <= r["confidence"] < hi]
        rows.append({"low": lo, "high": min(hi, 1.0), "n": len(grp),
                     "mean_confidence": (sum(r["confidence"] for r in grp) / len(grp)) if grp else None,
                     "accuracy": (sum(r["ok"] for r in grp) / len(grp)) if grp else None})
    return rows


def expected_calibration_error(results: list[dict[str, Any]]) -> float:
    rows = [r for r in calibration(results) if r["n"]]
    total = sum(r["n"] for r in rows) or 1
    return sum(r["n"] / total * abs(r["mean_confidence"] - r["accuracy"]) for r in rows)
