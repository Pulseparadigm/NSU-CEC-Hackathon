"""Role 1 - Temporal / NRW anomaly (Member A).

For each DMA, compare the latest metric row with that DMA's OWN recent history (never
absolute levels, never other DMAs):
  - night flow and apparent loss (inflow - metered) as robust z-scores (median / MAD)
  - CUSUM on night flow: a sustained upward shift, with the day it started
  - billing-artifact test: billed up, inflow flat, apparent loss negative (or billing_batch flag)
  - demand-surge test: billed AND inflow up together, night flow and apparent loss flat
Two entry points:
  assess_dma(conn, dma_id, as_of) -> dict  (rich: + `pattern`, `details` numbers for explanations)
  score(conn, dma_id, as_of)      -> app.contracts.RoleOutput (shared contract)
Patterns: suspected_physical_loss, billing_artifact, demand_surge, suspected_loss_with_demand_surge
(Member B's fusion reads this name; score() reports it as the shared name multi_cause), watch, normal,
insufficient_data.

Never reads `validation_labels` (ground truth). Wording stays at "suspected / unusual".
"""
from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from statistics import median
from typing import Any

from app.contracts import Evidence, RoleOutput
from app.db import get_as_of
from app.ingest.validate import parse_ts

ROLE = "temporal"
VERSION = "temporal_v1"
BASELINE_DAYS = 28
MIN_BASELINE_DAYS = 14
EXCLUDE_FROM_BASELINE = {"billing_batch", "stale", "estimated", "interpolated"}
CUSUM_K, CUSUM_H = 0.5, 5.0          # in robust-sd units
CUSUM_WINDOW_DAYS = 14
NEW_BILLED_RISE_SD = 2.0             # a 'new' billed rise = day-over-day jump of at least this many robust sd (leak + surge test)
LIVE_HOURS, OFFLINE_HOURS = 48, 96   # age of the latest observation vs the data clock


@dataclass
class Stat:
    median: float
    sd: float

    def z(self, x: float | None) -> float | None:
        return None if x is None else (x - self.median) / self.sd


def _robust(values: list[float], rel_floor: float, abs_floor: float) -> Stat:
    med = median(values)
    mad = median(abs(v - med) for v in values) * 1.4826
    return Stat(med, max(mad, abs(med) * rel_floor, abs_floor))


def _loss(row) -> float | None:
    if row["inflow_kl"] is None or row["metered_consumption_kl"] is None:
        return None
    return row["inflow_kl"] - row["metered_consumption_kl"]


def _flags(row) -> set[str]:
    return set((row["data_quality_flags"] or "").split("|")) - {""}


def _r(x: float | None, nd: int = 1) -> float | None:
    return None if x is None else round(x, nd)


def _clip01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _saturate(z: float | None, start: float = 1.5, scale: float = 4.0) -> float:
    """0 below `start` sd, then rises smoothly towards 1 (z=5.5 -> 0.63, z=9.5 -> 0.86)."""
    return 0.0 if z is None or z <= start else 1 - math.exp(-(z - start) / scale)


def _fmt_z(z: float | None) -> str:
    return "n/a" if z is None else f"{z:+.1f}"


def data_clock(conn: sqlite3.Connection) -> str:
    as_of = get_as_of(conn)
    if as_of:
        return as_of
    return conn.execute("SELECT MAX(ts) FROM dma_metrics").fetchone()[0]


def assess_dma(conn: sqlite3.Connection, dma_id: str, as_of: str | None = None) -> dict[str, Any]:
    as_of = as_of or data_clock(conn)
    clock = parse_ts(as_of)
    rows = conn.execute(
        "SELECT * FROM dma_metrics WHERE dma_id = ? AND ts <= ? ORDER BY ts, id", (dma_id, as_of)
    ).fetchall()
    out: dict[str, Any] = {"dma_id": dma_id, "role": ROLE, "version": VERSION, "as_of": as_of,
                           "score": 0.0, "pattern": "insufficient_data", "evidence": [], "freshness": "offline",
                           "confidence": 0.0, "details": {}}
    if not rows:
        out["evidence"].append({"code": "no_metrics", "text": "No metric rows for this DMA up to the data clock."})
        return out

    cur = rows[-1]
    cur_day = parse_ts(cur["ts"]).date()
    daily = [r for r in rows if r["ts"].endswith("T00:00:00Z")]
    start = cur_day - timedelta(days=BASELINE_DAYS)
    base = [r for r in daily if start <= parse_ts(r["ts"]).date() < cur_day and not (_flags(r) & EXCLUDE_FROM_BASELINE)]
    ev: list[dict[str, Any]] = []

    # ---- freshness of the latest observation
    flags = _flags(cur)
    observed = parse_ts(cur["observed_at"] or cur["ts"])
    age_h = (clock - observed).total_seconds() / 3600
    if age_h > OFFLINE_HOURS:
        freshness = "offline"
    elif "stale" in flags or age_h > LIVE_HOURS:
        freshness = "stale"
    else:
        freshness = "live"
    if freshness != "live":
        ev.append({"code": "metrics_not_fresh", "text": f"Latest metric values were observed at {cur['observed_at'] or cur['ts']} "
                   f"({age_h:.0f} h before the data clock) and are flagged {'|'.join(sorted(flags)) or 'none'}; "
                   "they are carried forward, not new readings.", "value": round(age_h, 1)})

    if len(base) < 3:
        out.update(pattern="insufficient_data", freshness=freshness, confidence=0.1, evidence=ev + [
            {"code": "short_history", "text": f"Only {len(base)} clean baseline days; no own-baseline test possible."}])
        return out

    night = _robust([r["night_flow_kl_h"] for r in base], 0.02, 0.1)
    loss = _robust([_loss(r) for r in base if _loss(r) is not None], 0.05, 2.0)
    metered = _robust([r["metered_consumption_kl"] for r in base], 0.01, 1.0)
    inflow = _robust([r["inflow_kl"] for r in base if r["inflow_kl"] is not None], 0.01, 1.0)
    z_night, z_loss = night.z(cur["night_flow_kl_h"]), loss.z(_loss(cur))
    z_met, z_in = metered.z(cur["metered_consumption_kl"]), inflow.z(cur["inflow_kl"])

    # ---- CUSUM on daily night flow (one value per day; the latest row stands in for its day)
    per_day: dict = {}
    for r in rows:
        d = parse_ts(r["ts"]).date()
        if d > cur_day - timedelta(days=CUSUM_WINDOW_DAYS):
            per_day[d] = r["night_flow_kl_h"]
    s, run_start = 0.0, None
    for d in sorted(per_day):
        s_new = max(0.0, s + night.z(per_day[d]) - CUSUM_K)
        if s_new == 0.0:
            run_start = None
        elif s == 0.0:
            run_start = d  # first day of the current upward run
        s = s_new
    cusum_alarm = s > CUSUM_H
    onset = run_start if cusum_alarm else None
    cusum_active = cusum_alarm and (z_night or 0) >= 2.5

    # ---- pattern tests
    artifact_flag = "billing_batch" in flags
    artifact_sig = (z_loss is not None and z_loss <= -3) and (z_met or 0) >= 3 and abs(z_in or 0) < 3
    artifact = artifact_flag or artifact_sig

    prev = next((r for r in reversed(daily) if parse_ts(r["ts"]).date() < cur_day), None)
    surge_vs_base = (z_met or 0) >= 2.5 and (z_in or 0) >= 2.5 and abs(z_loss or 0) < 2.5 and (z_night or 0) < 2.5
    surge_dod = False
    billed_jump_today = prev is None or (
        cur["metered_consumption_kl"] - prev["metered_consumption_kl"] >= NEW_BILLED_RISE_SD * metered.sd)
    if prev is not None and None not in (_loss(prev), _loss(cur), cur["inflow_kl"], prev["inflow_kl"]):
        d_met = cur["metered_consumption_kl"] - prev["metered_consumption_kl"]
        d_in = cur["inflow_kl"] - prev["inflow_kl"]
        d_loss = _loss(cur) - _loss(prev)
        d_night = cur["night_flow_kl_h"] - prev["night_flow_kl_h"]
        surge_dod = (d_met >= 3 * metered.sd and d_in >= 3 * metered.sd and abs(d_loss) < 3 * loss.sd
                     and abs(d_night) < 2 * night.sd)
    leak = not artifact and ((z_night or 0) >= 3 or ((z_loss or 0) >= 3 and (z_in or 0) >= 2) or cusum_active)
    # With a leak, loss and night flow are up anyway, so the surge test above cannot pass. Billed
    # consumption itself rising (with inflow) is the surge sign then: a leak alone leaves billed flat.
    # Only a NEW rise counts (billed already high since an earlier surge day is not a new surge).
    surge_with_loss = leak and (z_met or 0) >= 2.5 and (z_in or 0) >= 2.5 and billed_jump_today
    surge = (surge_vs_base or surge_dod or surge_with_loss) and not artifact
    if leak and surge:
        pattern = "suspected_loss_with_demand_surge"  # shared contract name: multi_cause (see to_role_output)
    elif leak:
        pattern = "suspected_physical_loss"
    elif artifact:
        pattern = "billing_artifact"
    elif surge:
        pattern = "demand_surge"
    elif (z_night or 0) >= 2 or (z_loss or 0) >= 2:
        pattern = "watch"
    else:
        pattern = "normal"

    # ---- score: strength of the physical-loss signal, 0..1
    s_night = _saturate(z_night)
    s_loss = _saturate(z_loss)
    s_cusum = _clip01(s / (2 * CUSUM_H)) if cusum_active else 0.0
    score = 0.45 * s_night + 0.35 * s_loss + 0.20 * s_cusum
    if artifact:
        score *= 0.2  # suppressed: the gap is explained by billing, not by water leaving the pipes
    excess_loss = max(0.0, (_loss(cur) or 0) - loss.median)

    # ---- evidence (numbers only; templates quote these)
    ev.append({"code": "night_flow", "value": _r(cur["night_flow_kl_h"]), "baseline": _r(night.median), "z": _r(z_night),
               "text": f"Night flow {cur['night_flow_kl_h']:.1f} kL/h vs own {len(base)}-day baseline {night.median:.1f} "
                       f"(z {_fmt_z(z_night)})."})
    ev.append({"code": "apparent_loss", "value": _r(_loss(cur)), "baseline": _r(loss.median), "z": _r(z_loss),
               "text": f"Apparent loss (inflow - billed) {_loss(cur):.1f} kL/day vs baseline {loss.median:.1f} "
                       f"(z {_fmt_z(z_loss)})." if _loss(cur) is not None else "Apparent loss unknown (no inflow value)."})
    if cusum_alarm:
        ev.append({"code": "cusum_shift", "value": round(s, 1), "onset": onset.isoformat() if onset else None,
                   "text": f"Sustained rise in night flow (CUSUM {s:.1f} > {CUSUM_H:g})"
                           + (f" since {onset.isoformat()}." if onset else ".")
                           + ("" if cusum_active else " Latest day is back near baseline; shift may be ending.")})
    if artifact:
        why = []
        if artifact_sig:
            why.append(f"billed {cur['metered_consumption_kl']:.1f} (z {_fmt_z(z_met)}) while inflow {cur['inflow_kl']:.1f} "
                       f"is flat (z {_fmt_z(z_in)}), so the gap is negative")
        if artifact_flag:
            why.append("row is flagged billing_batch")
        ev.append({"code": "billing_artifact", "text": "Likely billing artifact, not water loss: " + "; ".join(why)
                   + ". Suggest meter/billing audit, not a field crew."})
    if surge:
        ev.append({"code": "demand_surge", "text": f"Billed and inflow rose together (z {_fmt_z(z_met)} / {_fmt_z(z_in)}) with "
                   "night flow and loss steady: looks like higher demand (e.g. heat), not a leak."})
    recent_artifacts = [r["ts"][:10] for r in daily[-8:-1] if "billing_batch" in _flags(r)]
    if recent_artifacts and not artifact:
        ev.append({"code": "recent_billing_batch", "text": f"Billing batch on {', '.join(recent_artifacts)} excluded from the baseline."})
    if leak:
        ev.append({"code": "suspected_loss", "text": f"Unusual pattern consistent with suspected physical loss "
                   f"(about {excess_loss:.0f} kL/day above the usual gap); needs field verification."})

    # ---- confidence in this role's own reading
    conf = 0.9
    if len(base) < MIN_BASELINE_DAYS:
        conf *= 0.6
    if flags & {"estimated", "interpolated"}:
        conf *= 0.8
    if freshness == "stale":
        conf = min(conf, 0.5)
    elif freshness == "offline":
        conf = min(conf, 0.25)

    out.update(score=round(score, 3), pattern=pattern, evidence=ev, freshness=freshness, confidence=round(conf, 2),
               details={
                   "latest_ts": cur["ts"], "observed_at": cur["observed_at"] or cur["ts"], "flags": sorted(flags),
                   "baseline_days": len(base), "night_flow_kl_h": cur["night_flow_kl_h"], "night_baseline": _r(night.median, 2),
                   "night_z": _r(z_night, 2), "apparent_loss_kl": _r(_loss(cur)), "loss_baseline": _r(loss.median, 2),
                   "loss_z": _r(z_loss, 2), "metered_z": _r(z_met, 2), "inflow_z": _r(z_in, 2),
                   "cusum": round(s, 2), "cusum_alarm": cusum_alarm, "cusum_active": cusum_active,
                   "onset_day": onset.isoformat() if onset else None, "excess_loss_kl_day": round(excess_loss, 1),
                   "billing_artifact": artifact, "demand_surge": surge, "suspected_loss": leak,
               })
    return out


def run(conn: sqlite3.Connection, as_of: str | None = None) -> list[dict[str, Any]]:
    """Role 1 output for every DMA, highest score first."""
    as_of = as_of or data_clock(conn)
    dmas = [r[0] for r in conn.execute("SELECT dma_id FROM dma_master ORDER BY dma_id")]
    return sorted((assess_dma(conn, d, as_of) for d in dmas), key=lambda o: -o["score"])


def to_role_output(o: dict[str, Any]) -> RoleOutput:
    """Rich role dict -> shared contract model (evidence text goes to `note`)."""
    ev = [Evidence(label=e["code"].replace("_", " ").capitalize(), value=e.get("value"), note=e.get("text"),
                   source=e.get("source")) for e in o["evidence"]]
    pattern = {"watch": "normal", "suspected_loss_with_demand_surge": "multi_cause"}.get(o.get("pattern"), o.get("pattern"))
    status = "no_data" if o.get("pattern") == "insufficient_data" else "ok"
    return RoleOutput(dma_id=o["dma_id"], role=o["role"], score=min(1.0, max(0.0, o["score"])), evidence=ev,
                      freshness=o["freshness"], confidence=min(1.0, max(0.0, o["confidence"])), as_of=o["as_of"],
                      pattern=pattern, status=status)


def score(conn: sqlite3.Connection, dma_id: str, as_of: str | None = None) -> RoleOutput:
    """Contract entry point for fusion: Role 1 output for one DMA."""
    return to_role_output(assess_dma(conn, dma_id, as_of))
