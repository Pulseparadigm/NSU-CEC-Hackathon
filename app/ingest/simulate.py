"""Simulated cases for checking and tuning the fusion policy (Member B), never the ground truth.

Each case puts ONE new situation on top of the normal baseline (+ 28-day history) for one DMA,
on 2025-12-02, then you run the roles and fusion and compare with the case's label. The label
lives only in the Python `Case` object; nothing label-like is written to the database.

Case kinds (magnitudes are random within the ranges, so some cases are hard on purpose):
  leak                night flow +12..60 %, extra loss = extra night flow x 24 x 0.5..0.8
  billing_artifact    billed +20..45 %, inflow flat, flag billing_batch
  demand_surge        billed and inflow +6..15 % together, night flow flat
  multi_cause         leak + demand surge on the same day
  report_flood        5..12 reports in 30 min (many copies, mostly social), metrics normal
  leak_stale          leak, then the feed goes stale/offline: flags-only overlay + sensor status
  normal              an ordinary day (negative control), sometimes with 1-2 ordinary reports
Only DMAs with a clean history are used (GUL-014 and MDP-007 already contain real leaks).

Usage (Member B):
    from app.ingest.simulate import make_cases, split, case_db
    tune, holdout = split(make_cases(n=120, seed=7))
    for case in tune:
        with case_db(case) as conn:              # fresh in-memory DB: baseline + history + this case
            result = my_fusion(conn, case.as_of)  # your code
            compare(result_for(case.dma_id), case.expected)
Adopt new weights only if they are clearly better on `holdout` as well.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any, Iterator

import numpy as np

from .report_history import bn_locative
from .validate import format_ts

VERSION = "simulate_v1"
CASE_DMAS = ("DMA-DHN-003", "DMA-UTT-011", "DMA-JTR-002", "DMA-BRD-005", "DMA-MOT-012", "DMA-MDP-019")
KINDS = ("leak", "billing_artifact", "demand_surge", "multi_cause", "report_flood", "leak_stale", "normal")
DAY = datetime(2025, 12, 2, tzinfo=timezone.utc)

# What a good decision looks like for each kind (patterns as Role 1 / fusion name them).
#   patterns         acceptable pattern names (Role 1 or fusion naming)
#   field_crew       True  = a crew should go out to look for a LEAK (acoustic survey suggested and actionable);
#                    False = no leak crew: billing artifact (meter audit instead), demand surge, quiet day, and
#                            report_flood (verify first; a field VERIFICATION visit is fine, a leak survey is not)
#                    leak_stale is True, but a person must confirm first (see review_required / max_confidence)
#   review_required  True = the decision must ask for human review; None = not checked
#   max_confidence   upper limit the decision's confidence must stay under; None = not checked
EXPECTED: dict[str, dict[str, Any]] = {
    "leak": {"patterns": {"suspected_physical_loss"}, "field_crew": True, "review_required": None, "max_confidence": None},
    "billing_artifact": {"patterns": {"billing_artifact"}, "field_crew": False, "review_required": None, "max_confidence": None},
    "demand_surge": {"patterns": {"demand_surge"}, "field_crew": False, "review_required": None, "max_confidence": None},
    "multi_cause": {"patterns": {"multi_cause", "suspected_loss_with_demand_surge"}, "field_crew": True,
                    "review_required": None, "max_confidence": None},
    "report_flood": {"patterns": {"report_cluster_unverified", "verification_first"}, "field_crew": False,
                     "review_required": True, "max_confidence": 0.6},
    "leak_stale": {"patterns": {"suspected_physical_loss"}, "field_crew": True, "review_required": True,
                   "max_confidence": 0.6},
    "normal": {"patterns": {"normal", "watch"}, "field_crew": False, "review_required": None, "max_confidence": None},
}

FLOOD_TEXTS = [("{bn_at} পানি নেই", "bn"), ("{en} e pani nai", "mixed"),  # Banglish -> "mixed"
               ("No water at {en}", "en"),
               ("{bn_at} চাপ একদম কম", "bn"), ("help {en} water", "en")]


@dataclass
class Case:
    case_id: str
    kind: str
    dma_id: str
    as_of: str
    metrics: list[dict] = field(default_factory=list)      # CSV-style rows for ingest_rows("dma_metrics")
    reports: list[dict] = field(default_factory=list)      # CSV-style rows for ingest_rows("citizen_reports")
    feed_status: dict | None = None                         # scenario-C style document
    params: dict = field(default_factory=dict)             # the random magnitudes used (for analysis)

    @property
    def expected(self) -> dict[str, Any]:
        return EXPECTED[self.kind]


# ---------------------------------------------------------------- baseline (built once, copied per case)
_BASE: sqlite3.Connection | None = None


def base_db() -> sqlite3.Connection:
    """In-memory DB with baseline + generated history (no scenarios). Built once per process."""
    global _BASE
    if _BASE is None:
        from .db import connect
        from .pipeline import rebuild

        _BASE = connect(":memory:")
        rebuild(_BASE)
    return _BASE


def _normals(conn: sqlite3.Connection, dma_id: str) -> dict[str, float]:
    rows = conn.execute(
        "SELECT metered_consumption_kl m, night_flow_kl_h n, inflow_kl i FROM dma_metrics"
        " WHERE dma_id = ? AND data_quality_flags = 'ok' AND ts LIKE '%T00:00:00Z' ORDER BY ts DESC LIMIT 28", (dma_id,)
    ).fetchall()
    return {"metered": median(r["m"] for r in rows), "night": median(r["n"] for r in rows),
            "loss": median(r["i"] - r["m"] for r in rows)}


def _landmark(conn, dma_id: str) -> dict:
    r = conn.execute("SELECT landmark, aliases, lat, lon FROM landmarks WHERE dma_id = ? LIMIT 1", (dma_id,)).fetchone()
    al = [a.strip() for a in (r["aliases"] or "").split("|") if a.strip()]
    bn = [a for a in al if any("ঀ" <= ch <= "৿" for ch in a)] or [r["landmark"]]
    en = [a for a in al if a not in bn] or [r["landmark"]]
    return {"landmark": r["landmark"], "bn": bn[0], "en": en[0], "lat": r["lat"], "lon": r["lon"]}


def _metric_row(dma_id: str, metered: float, night: float, inflow: float, flags: str = "ok") -> dict:
    night = min(night, inflow / 24 * 0.95)
    return {"dma_id": dma_id, "ts": format_ts(DAY), "metered_consumption_kl": f"{metered:.1f}",
            "night_flow_kl_h": f"{night:.1f}", "inflow_kl": f"{inflow:.1f}", "data_quality_flags": flags}


def _flood(rng, case_id: str, dma_id: str, lm: dict, n: int, start: datetime) -> list[dict]:
    rows, first_id = [], None
    for k in range(n):
        tpl, lang = FLOOD_TEXTS[0] if (k and rng.random() < 0.55) else FLOOD_TEXTS[rng.integers(len(FLOOD_TEXTS))]
        rid = f"RPT-S-{case_id[4:]}-{k + 1:02d}"
        copy = k > 0 and tpl == FLOOD_TEXTS[0][0]
        located = rng.random() < 0.4
        rows.append({
            "report_id": rid, "ts": format_ts(start + timedelta(minutes=int(k * 30 / max(n - 1, 1)))),
            "channel": "social" if rng.random() < 0.8 else "app", "text": tpl.format(bn=lm["bn"], bn_at=bn_locative(lm["bn"]), en=lm["en"]),
            "language": lang, "landmark": lm["landmark"], "dma_id_hint": dma_id if rng.random() < 0.5 else "",
            "lat": f"{lm['lat'] + rng.normal(0, 0.001):.4f}" if located else "",
            "lon": f"{lm['lon'] + rng.normal(0, 0.001):.4f}" if located else "",
            "duplicate_of": first_id if copy and first_id else "",
        })
        first_id = first_id or rid
    return rows


def make_cases(n: int = 120, seed: int = 7) -> list[Case]:
    """`n` simulated cases, kinds in equal shares, reproducible from `seed`."""
    conn = base_db()
    rng = np.random.default_rng(seed)
    cases = []
    for i in range(n):
        kind = KINDS[i % len(KINDS)]
        dma_id = CASE_DMAS[int(rng.integers(len(CASE_DMAS)))]
        nm, lm = _normals(conn, dma_id), _landmark(conn, dma_id)
        case_id = f"SIM-{i + 1:04d}"
        metered = nm["metered"] * (1 + rng.normal(0, 0.01))
        night = nm["night"] * (1 + rng.normal(0, 0.015))
        loss = nm["loss"] * (1 + rng.normal(0, 0.05))
        params: dict[str, Any] = {}
        as_of = DAY
        reports: list[dict] = []
        feed = None
        if kind in ("leak", "multi_cause", "leak_stale"):
            up = float(rng.uniform(0.12, 0.60))
            share = float(rng.uniform(0.5, 0.8))
            night += nm["night"] * up
            loss += nm["night"] * up * 24 * share
            params.update(night_up=round(up, 3), loss_share=round(share, 2))
        if kind in ("demand_surge", "multi_cause"):
            surge = float(rng.uniform(0.06, 0.15))
            metered *= 1 + surge
            params["demand_up"] = round(surge, 3)
        if kind == "billing_artifact":
            jump = float(rng.uniform(0.20, 0.45))
            row = _metric_row(dma_id, metered * (1 + jump), night, metered + loss, "billing_batch")
            params["billed_up"] = round(jump, 3)
        else:
            row = _metric_row(dma_id, metered, night, metered + loss)
        if kind == "report_flood":
            k = int(rng.integers(5, 13))
            start = DAY + timedelta(hours=int(rng.integers(10, 18)))
            reports = _flood(rng, case_id, dma_id, lm, k, start)
            as_of = start + timedelta(minutes=60)
            params["reports"] = k
        elif kind in ("leak", "normal") and rng.random() < 0.3:
            start = DAY + timedelta(hours=int(rng.integers(6, 18)))
            reports = _flood(rng, case_id, dma_id, lm, int(rng.integers(1, 3)), start)
            as_of = start + timedelta(minutes=60)
            params["reports"] = len(reports)
        if kind == "leak_stale":
            status = "stale" if rng.random() < 0.5 else "offline"
            last_live = DAY + timedelta(hours=int(rng.integers(1, 6)))
            as_of = DAY + timedelta(hours=18)
            feed = {"global_ingest_status": "degraded",
                    "sensors": [{"sensor_id": f"SNS-SIM-{dma_id[4:]}", "dma_id": dma_id, "feed_status": status,
                                 "last_live_at": format_ts(last_live)}],
                    "dma_metric_overlay": [{"dma_id": dma_id, "ts": format_ts(as_of), "data_quality_flags": ["stale"]}]}
            params["feed"] = status
        cases.append(Case(case_id, kind, dma_id, format_ts(as_of), [row], reports, feed, params))
    return cases


def split(cases: list[Case], holdout_share: float = 0.3, seed: int = 11) -> tuple[list[Case], list[Case]]:
    """(tune, holdout): use `tune` to choose weights, `holdout` only to confirm them."""
    idx = np.random.default_rng(seed).permutation(len(cases))
    cut = int(len(cases) * (1 - holdout_share))
    return [cases[i] for i in sorted(idx[:cut])], [cases[i] for i in sorted(idx[cut:])]


def apply_case(conn: sqlite3.Connection, case: Case) -> None:
    from .loader import ingest_rows
    from .scenarios import advance_clock, apply_feed_status

    src = f"simulated_{case.case_id}"
    if case.metrics:
        ingest_rows(conn, "dma_metrics", case.metrics, source=src)
    if case.reports:
        ingest_rows(conn, "citizen_reports", case.reports, source=src)
    if case.feed_status:
        apply_feed_status(conn, case.feed_status, src)
    advance_clock(conn, case.as_of)


@contextmanager
def case_db(case: Case) -> Iterator[sqlite3.Connection]:
    """Fresh in-memory copy of the baseline DB with this case applied."""
    from .db import connect

    conn = connect(":memory:")
    base_db().backup(conn)
    try:
        apply_case(conn, case)
        yield conn
    finally:
        conn.close()
