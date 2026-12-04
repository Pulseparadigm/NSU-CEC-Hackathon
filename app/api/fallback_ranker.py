"""Built-in multi-criteria ranker + conservative policy.

Two jobs:
1. Stand-in for Member B's `app.fusion` while it is being built (ranker="builtin").
2. Permanent safety net: if the fusion layer raises or is switched off, the API serves this
   ranker with review_required on every item (ranker="fallback").

Deliberately simple and transparent: own-baseline comparisons, explicit weights, hard caps on
confidence for stale/offline data. Never reads ground_truth_tag.
"""
from __future__ import annotations

import math
import re
import sqlite3
from statistics import median
from typing import Any, Optional

from app.api.timeutil import hours_between, parse_ts
from app.contracts import PATTERN_LABELS, Evidence, Factor, QueueItem, RoleOutput

WEIGHTS = {"temporal": 0.35, "hydraulic": 0.20, "reports": 0.15, "impact": 0.30}
SEVERITY = {"low": 0.3, "medium": 0.6, "high": 0.9}
WO_TYPE_WEIGHT = {"suspected_leak": 1.0, "pressure_survey": 0.6, "meter_audit": 0.3, "illegal_connection_review": 0.3}
SITE_WEIGHT = {"hospital": 1.0, "clinic": 0.8, "school": 0.6, "other": 0.3}
CONF_CAP = {"stale": 0.5, "offline": 0.3}
REPORT_WINDOW_H = 6.0
CRITICAL_RADIUS_M = 400.0
CREW_FOR_PATTERN = {
    "suspected_physical_loss": "acoustic_survey", "multi_cause": "acoustic_survey",
    "billing_artifact": "meter_audit", "report_cluster_unverified": "pressure_survey",
    "pressure_stress": "pressure_survey",
}
NEXT_STEP = {
    "suspected_physical_loss": "Acoustic survey to verify the suspected leak before any excavation",
    "multi_cause": "Acoustic survey to verify the loss share; treat the demand-surge share separately",
    "billing_artifact": "NRW analyst / meter audit to confirm the billing batch; no leak crew needed",
    "report_cluster_unverified": "Verification first: call back reporters and take a pressure reading; do not dispatch on reports alone",
    "demand_surge": "Monitor; no leak action. Re-check night flow on the next daily reading",
    "pressure_stress": "Pressure survey to check the open pressure event",
    "normal": "Routine monitoring",
    "insufficient_data": "NRW analyst review; baseline too short to judge",
}
BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
BN_CONF = {"low": "কম", "medium": "মাঝারি", "high": "বেশি"}
BN_STEP = {
    "suspected_physical_loss": "শব্দ শনাক্তকারী যন্ত্র দিয়ে মাঠে গিয়ে লিক আছে কিনা যাচাই করা",
    "multi_cause": "শব্দ শনাক্তকারী যন্ত্র দিয়ে মাঠে গিয়ে লিক আছে কিনা যাচাই করা",
    "report_cluster_unverified": "অভিযোগকারীদের সাথে যোগাযোগ করে ও পানির চাপ মেপে যাচাই করা",
    "billing_artifact": "মিটার ও বিলিং তথ্য যাচাই করা",
    "demand_surge": "পর্যবেক্ষণ চালিয়ে যাওয়া",
    "pressure_stress": "পানির চাপ জরিপ করা",
}


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _band(c: float) -> str:
    return "high" if c >= 0.75 else ("medium" if c >= 0.5 else "low")


def _haversine_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _norm_text(t: str) -> str:
    return re.sub(r"[\W_]+", " ", (t or "").lower()).strip()


# ------------------------------------------------------------------ roles
def role_temporal(dma_id: str, rows: list[sqlite3.Row], as_of: Optional[str]) -> tuple[RoleOutput, dict]:
    vals = [r for r in rows if r["source"] != "overlay_flags"]
    ctx: dict[str, Any] = {"uplift": None, "excess_loss": None, "loss": None}
    if not vals:
        return RoleOutput(dma_id=dma_id, role="temporal", score=0.0, confidence=0.2, status="no_data",
                          pattern="insufficient_data", as_of=as_of,
                          evidence=[Evidence(label="No metric readings")]), ctx

    def loss(r):
        return (r["inflow_kl"] or 0) - (r["metered_consumption_kl"] or 0)

    def artifact(r):
        return "billing_batch" in (r["data_quality_flags"] or "") or loss(r) < 0

    latest = vals[-1]
    ctx["loss"] = loss(latest)
    ev = [Evidence(label="Night flow (latest)", value=latest["night_flow_kl_h"], unit="kL/h",
                   source=f"dma_metrics {latest['ts']} ({latest['source']})"),
          Evidence(label="Apparent loss (inflow - metered)", value=round(loss(latest), 1), unit="kL/day",
                   source=f"dma_metrics {latest['ts']}")]
    if len(vals) < 2:
        ev.append(Evidence(label="History", value=len(vals), unit="days", note="too short for an own-baseline comparison"))
        return RoleOutput(dma_id=dma_id, role="temporal", score=0.1, confidence=0.3, pattern="insufficient_data",
                          as_of=latest["ts"], evidence=ev), ctx

    base_rows = vals[:-3] if len(vals) >= 5 else vals[:-1]
    clean = [r for r in base_rows if not artifact(r)] or base_rows
    base_nf = median(r["night_flow_kl_h"] for r in clean)
    base_loss = median(loss(r) for r in clean)
    uplift = (latest["night_flow_kl_h"] - base_nf) / base_nf if base_nf else 0.0
    excess = loss(latest) - base_loss
    ctx.update(uplift=uplift, excess_loss=excess, base_loss=base_loss)
    ev += [Evidence(label="Night flow vs own baseline", value=f"{uplift:+.0%}",
                    note=f"baseline median {base_nf:.1f} kL/h over {len(clean)} day(s)"),
           Evidence(label="Apparent loss vs own baseline", value=f"{excess:+.1f}", unit="kL/day",
                    note=f"baseline median {base_loss:.1f} kL/day")]

    artifact_now = artifact(latest)
    prev = vals[-2]
    surge = False
    if prev["metered_consumption_kl"] and prev["inflow_kl"] and prev["night_flow_kl_h"]:
        dm = latest["metered_consumption_kl"] / prev["metered_consumption_kl"] - 1
        di = (latest["inflow_kl"] or 0) / prev["inflow_kl"] - 1
        dn = abs(latest["night_flow_kl_h"] / prev["night_flow_kl_h"] - 1)
        dl = abs(loss(latest) - loss(prev))
        surge = dm > 0.04 and di > 0.04 and dn < 0.05 and dl < max(15.0, 0.2 * abs(loss(prev)))
        if surge:
            ev.append(Evidence(label="Demand surge signature", value=f"metered {dm:+.0%}, inflow {di:+.0%}",
                               note="night flow flat, apparent loss about the same"))
    leak = (not artifact_now) and uplift > 0.08 and excess > max(10.0, 0.3 * abs(base_loss))
    recent_art = [r["ts"][:10] for r in vals[-4:-1] if artifact(r)]
    if artifact_now:
        ev.append(Evidence(label="Billing artifact signature", value="billing_batch / negative apparent loss",
                           note="metered up while inflow flat - suppressing leak signal"))
    elif recent_art:
        ev.append(Evidence(label="Earlier billing artifact (suppressed)", value=", ".join(recent_art)))

    if artifact_now:
        pattern, score = "billing_artifact", 0.1
    elif leak and surge:
        pattern, score = "multi_cause", _clamp(0.5 + uplift * 1.5)
    elif leak:
        pattern, score = "suspected_physical_loss", _clamp(0.5 + uplift * 1.5 + 0.1 * _clamp(excess / max(base_loss, 1)))
    elif surge:
        pattern, score = "demand_surge", 0.25
    else:
        pattern, score = "normal", _clamp(uplift * 2, 0, 0.3)
    conf = 0.8 if len(vals) >= 5 else (0.65 if len(vals) >= 3 else 0.45)
    flags_now = rows[-1]["data_quality_flags"] or ""
    fresh = "stale" if ("stale" in flags_now or "estimated" in flags_now) else "live"
    return RoleOutput(dma_id=dma_id, role="temporal", score=round(score, 3), confidence=conf, pattern=pattern,
                      freshness=fresh, as_of=latest["observed_at"] or latest["ts"], evidence=ev), ctx


def dma_freshness(conn: sqlite3.Connection, dma_id: str) -> tuple[str, Optional[str]]:
    s = conn.execute("SELECT feed_status, last_live_at FROM sensor_status WHERE dma_id=? "
                     "ORDER BY CASE feed_status WHEN 'offline' THEN 0 WHEN 'stale' THEN 1 ELSE 2 END LIMIT 1",
                     (dma_id,)).fetchone()
    if s:
        return s["feed_status"], s["last_live_at"]
    p = conn.execute("SELECT feed_status, COALESCE(ts_end, ts_start) AS t FROM pressure_events WHERE dma_id=? "
                     "ORDER BY ts_start DESC LIMIT 1", (dma_id,)).fetchone()
    if p and p["feed_status"]:
        return p["feed_status"], None
    return "unknown", None


def role_hydraulic(conn, dma_id: str, as_of: Optional[str]) -> RoleOutput:
    freshness, last_live = dma_freshness(conn, dma_id)
    ev: list[Evidence] = []
    p_score = 0.0
    for e in conn.execute("SELECT * FROM pressure_events WHERE dma_id=?", (dma_id,)):
        open_now = e["ts_end"] is None or (as_of is not None and e["ts_end"] > as_of)
        age_end = hours_between(as_of, e["ts_end"]) if e["ts_end"] else None
        w = SEVERITY.get(e["severity"], 0.3)
        if open_now:
            p_score = max(p_score, w)
            ev.append(Evidence(label="Open pressure event", value=f"{e['severity']} {e['pressure_kpa']:.0f} kPa",
                               source=e["event_id"], note=f"since {e['ts_start']}"))
        elif age_end is not None and age_end <= 48:
            p_score = max(p_score, w * 0.5)
            ev.append(Evidence(label="Recent pressure event (closed)", value=f"{e['severity']} {e['pressure_kpa']:.0f} kPa",
                               source=e["event_id"], note=f"ended {e['ts_end']}"))
    wo_score = 0.0
    for wo in conn.execute("SELECT * FROM work_orders WHERE dma_id=? AND status!='closed'", (dma_id,)):
        age_d = (hours_between(as_of, wo["opened_at"]) or 0) / 24
        sla = wo["sla_hours_remaining"]
        s = WO_TYPE_WEIGHT.get(wo["type"], 0.3) * (0.7 * _clamp(age_d / 14) + (0.3 if sla is not None and sla < 48 else 0))
        wo_score = max(wo_score, s)
        ev.append(Evidence(label=f"Open work order ({wo['type']})", value=f"{age_d:.0f} days open",
                           source=wo["wo_id"], note=f"SLA {sla:.0f} h left; owner {wo['assignee_role'] or 'unassigned'}"
                           if sla is not None else None))
    score = 1 - (1 - p_score) * (1 - 0.8 * wo_score)
    if freshness in ("stale", "offline"):
        lag = hours_between(as_of, last_live)
        ev.append(Evidence(label="Pressure feed", value=freshness, source="sensor_status",
                           note=f"last live {last_live}" + (f" ({lag * 60:.0f} min before as-of)" if lag else "")))
    elif freshness == "unknown":
        ev.append(Evidence(label="Pressure feed", value="no sensor in data", note="hydraulic evidence limited"))
    conf = {"live": 0.8, "stale": 0.45, "offline": 0.25}.get(freshness, 0.5)
    return RoleOutput(dma_id=dma_id, role="hydraulic", score=round(_clamp(score), 3), confidence=conf,
                      freshness=freshness, as_of=last_live or as_of, evidence=ev,
                      pattern="pressure_stress" if p_score >= 0.6 else None)


def role_reports(conn, dma_id: str, as_of: Optional[str]) -> tuple[RoleOutput, dict]:
    rows = conn.execute("SELECT * FROM reports WHERE resolved_dma_id=? ORDER BY ts", (dma_id,)).fetchall()
    recent = [r for r in rows if as_of is None or (r["ts"] <= as_of and (hours_between(as_of, r["ts"]) or 0) <= REPORT_WINDOW_H)]
    root: dict[str, str] = {}
    by_text: dict[str, str] = {}
    for r in recent:
        key = r["duplicate_of"] or by_text.get(_norm_text(r["text"])) or r["report_id"]
        root[r["report_id"]] = root.get(key, key)
        by_text.setdefault(_norm_text(r["text"]), root[r["report_id"]])
    unique = len(set(root.values()))
    total = len(recent)
    burst = False
    if total >= 5:
        ts = sorted(parse_ts(r["ts"]) for r in recent)
        burst = any((ts[i + 4] - ts[i]).total_seconds() <= 3600 for i in range(len(ts) - 4))
    score = 1 - math.exp(-unique / 4) if unique else 0.0
    ev = [Evidence(label=f"Reports in last {REPORT_WINDOW_H:.0f} h", value=total,
                   note=f"{unique} unique after dedup (duplicate_of + identical text)")]
    if total:
        ev.append(Evidence(label="Echo ratio", value=f"{1 - unique / total:.0%}", note="share of repeated posts"))
    if burst:
        ev.append(Evidence(label="Burst", value="yes", note=">=5 reports within 60 min: volume is not proof"))
    older = len(rows) - total
    if older:
        ev.append(Evidence(label="Older reports (outside window)", value=older))
    review = conn.execute("SELECT COUNT(*) FROM reports WHERE resolved_dma_id IS NULL AND review_flag=1").fetchone()[0]
    if review:
        ev.append(Evidence(label="Unmapped reports (city-wide) needing review", value=review))
    conf = 0.5 if total else 0.6
    return RoleOutput(dma_id=dma_id, role="reports", score=round(score, 3), confidence=conf, as_of=as_of, freshness="live",
                      evidence=ev), {"total": total, "unique": unique, "burst": burst}


def role_impact(conn, dma: sqlite3.Row, as_of: Optional[str], excess_loss: Optional[float],
                artifact: bool, max_pop: int) -> RoleOutput:
    site_sum, ev = 0.0, []
    for s in conn.execute("SELECT * FROM critical_sites"):
        d = _haversine_m(dma["centroid_lat"], dma["centroid_lon"], s["lat"], s["lon"])
        if s["dma_id"] == dma["dma_id"] or d <= CRITICAL_RADIUS_M:
            site_sum += SITE_WEIGHT.get(s["site_type"], 0.3)
            ev.append(Evidence(label=f"Critical site ({s['site_type']})", value=s["name"], unit=None,
                               source=s["site_id"], note=f"{d:.0f} m from DMA centroid"))
    site = _clamp(site_sum / 1.5)
    pop = (dma["population_est"] or 0) / max(max_pop, 1)
    nrw = 0.0 if artifact or excess_loss is None else _clamp(excess_loss / 100)
    if excess_loss is not None and not artifact and excess_loss > 0:
        lo, hi = max(0, excess_loss * 0.85), excess_loss * 1.15
        ev.append(Evidence(label="Excess NRW band", value=f"{lo:.0f}-{hi:.0f}", unit="kL/day",
                           note="above own baseline apparent loss"))
    sla_row = conn.execute("SELECT MIN(sla_hours_remaining) FROM work_orders WHERE dma_id=? AND status!='closed'",
                           (dma["dma_id"],)).fetchone()[0]
    sla = 0.0 if sla_row is None else (1.0 if sla_row < 24 else 0.6 if sla_row < 48 else 0.3 if sla_row < 96 else 0.0)
    ev.append(Evidence(label="Population (est.)", value=dma["population_est"]))
    score = 0.35 * site + 0.25 * pop + 0.25 * nrw + 0.15 * sla
    return RoleOutput(dma_id=dma["dma_id"], role="impact", score=round(_clamp(score), 3), confidence=0.7,
                      as_of=as_of, evidence=ev)


# ------------------------------------------------------------------ policy
def build_queue(conn: sqlite3.Connection, as_of: Optional[str], disabled_roles: set[str],
                forced_fallback: bool = False) -> list[QueueItem]:
    dmas = conn.execute("SELECT * FROM dma_master ORDER BY dma_id").fetchall()
    max_pop = max([d["population_est"] or 0 for d in dmas] or [1])
    snapshot = {r["dma_id"]: r for r in conn.execute("SELECT * FROM rank_snapshot")}
    items: list[QueueItem] = []
    ctx: dict[str, tuple] = {}
    for dma in dmas:
        dma_id = dma["dma_id"]
        rows = conn.execute("SELECT * FROM dma_metrics WHERE dma_id=? AND source!='invalid_ingest' "
                            "AND (? IS NULL OR ts<=?) ORDER BY ts, id", (dma_id, as_of, as_of)).fetchall()
        t_out, t_ctx = role_temporal(dma_id, rows, as_of)
        h_out = role_hydraulic(conn, dma_id, as_of)
        r_out, r_ctx = role_reports(conn, dma_id, as_of)
        i_out = role_impact(conn, dma, as_of, t_ctx.get("excess_loss"), t_out.pattern == "billing_artifact", max_pop)
        outs = {"temporal": t_out, "hydraulic": h_out, "reports": r_out, "impact": i_out}
        for name in disabled_roles:
            if name in outs:
                outs[name] = RoleOutput(dma_id=dma_id, role=name, score=0, confidence=0, status="down",
                                        evidence=[Evidence(label="Role unavailable", note="excluded from fusion")])
        active = {k: v for k, v in outs.items() if v.status != "down"}
        wsum = sum(WEIGHTS[k] for k in active) or 1.0
        factors = [Factor(name=k, weight=round(WEIGHTS[k] / wsum, 3), raw=v.score,
                          contribution=round(WEIGHTS[k] / wsum * v.score, 3),
                          detail=(v.evidence[0].label if v.evidence else None)) for k, v in active.items()]
        priority = sum(f.contribution for f in factors)

        # ---- pattern + confidence (rule table, see context/03_PLAN_AND_DECISIONS.md)
        t_pat = t_out.pattern if "temporal" in active else "insufficient_data"
        rep_strong = "reports" in active and r_out.score >= 0.35
        hyd_strong = "hydraulic" in active and h_out.score >= 0.5
        caveats: list[str] = []
        alternatives: list[str] = []
        if t_pat in ("suspected_physical_loss", "multi_cause"):
            pattern = t_pat
            support = int(rep_strong) + int(hyd_strong)
            conf = 0.6 + 0.12 * support if pattern == "suspected_physical_loss" else 0.7
            alternatives += ["Billing artifact - rejected: no billing_batch flag and apparent loss positive",
                             "Demand surge only - rejected: night flow rose, which demand does not explain"
                             if pattern == "suspected_physical_loss" else
                             "Demand surge only - partly: metered and inflow rose today, but night flow is already elevated"]
            if not support:
                caveats.append("Meter signal not yet corroborated by reports or pressure")
        elif t_pat == "billing_artifact":
            pattern, conf = "billing_artifact", 0.7
            priority *= 0.6
            alternatives.append("Physical leak - rejected: inflow flat while metered jumped (negative apparent loss)")
        elif rep_strong and t_pat in ("normal", "insufficient_data", "demand_surge"):
            pattern, conf = "report_cluster_unverified", 0.45
            caveats.append("Reports rose while meter metrics stay flat: verification first")
            if r_ctx.get("burst"):
                caveats.append(f"Burst of {r_ctx['total']} posts ({r_ctx['unique']} unique): repetition is not evidence")
            alternatives += ["Physical leak - not supported: night flow and apparent loss at baseline",
                             "Local supply interruption or private-side issue - possible, needs a call-back"]
        elif t_pat == "demand_surge":
            pattern, conf = "demand_surge", 0.6
            alternatives.append("Physical leak - rejected: night flow flat and apparent loss unchanged")
        elif t_pat == "insufficient_data":
            pattern, conf = "insufficient_data", 0.35
            caveats.append("History too short for an own-baseline comparison")
        elif hyd_strong and h_out.pattern == "pressure_stress":
            pattern, conf = "pressure_stress", 0.5
        else:
            pattern, conf = "normal", 0.65

        # ---- freshness: cap confidence, freeze rank
        freshness = h_out.freshness if "hydraulic" in active else "unknown"
        _, last_live = dma_freshness(conn, dma_id)
        frozen_at = None
        if freshness in CONF_CAP:
            conf = min(conf, CONF_CAP[freshness])
            lag = hours_between(as_of, last_live)
            caveats.append(f"Pressure feed {freshness}" + (f" for {lag * 60:.0f} min" if lag else "")
                           + f" (last live {last_live}); confidence capped at {CONF_CAP[freshness]:.0%}")
            snap = snapshot.get(dma_id)
            if snap is not None:
                priority = snap["priority_score"]
                frozen_at = last_live or snap["as_of"]
                caveats.append(f"Rank frozen at last live reading {frozen_at}")
        flags = rows[-1]["data_quality_flags"] if rows else ""
        if rows and any(f in flags for f in ("stale", "estimated")):
            caveats.append(f"Latest metric flags: {flags} (readings carried forward from {rows[-1]['observed_at']})")
            conf = min(conf, 0.5)
        last_obs = rows[-1]["observed_at"] if rows else None
        late_h = hours_between(as_of, last_obs)
        if late_h is not None and late_h > 48:
            caveats.append(f"Latest meter reading is {late_h:.0f} h old")
            conf = min(conf, 0.6)
        down = [k for k, v in outs.items() if v.status == "down"]
        if down:
            conf = max(0.0, conf - 0.1 * len(down))
            caveats.append(f"Role(s) down: {', '.join(down)} - fused remaining roles only")
        if forced_fallback:
            caveats.append("Fusion layer unavailable - fallback ranker, manual review required")

        review = (forced_fallback or bool(down) or conf < 0.6 or freshness in CONF_CAP
                  or pattern in ("report_cluster_unverified", "insufficient_data"))
        next_step = NEXT_STEP[pattern]
        if freshness in CONF_CAP:
            next_step += "; confirm with a manual pressure reading first"
        crew_type = CREW_FOR_PATTERN.get(pattern)
        evidence = [e for o in active.values() for e in o.evidence[:3]]
        item = QueueItem(
            dma_id=dma_id, dma_name=dma["name"], priority_score=round(_clamp(priority), 3), pattern=pattern,
            pattern_label=PATTERN_LABELS[pattern], confidence=round(_clamp(conf), 2), confidence_band=_band(conf),
            review_required=review, freshness=freshness, rank_frozen_at=frozen_at, factors=factors,
            evidence=evidence, role_outputs=list(outs.values()), next_step=next_step,
            recommended_crew=crew_type, caveats=caveats, alternatives=alternatives,
            human_decisions=["Dispatch is a human decision - the platform never dispatches automatically",
                             "Whether field findings justify excavation or a billing correction"],
        )
        ctx[dma_id] = (t_ctx, r_ctx, last_live)
        items.append(item)

    items.sort(key=lambda i: (-i.priority_score, i.dma_id))
    for n, it in enumerate(items, start=1):
        it.rank = n
    _apply_crew_limits(conn, items, as_of)
    for it in items:  # text last, so it can quote the final rank and crew caveats
        t_ctx, r_ctx, last_live = ctx[it.dma_id]
        it.explanation_en = _explain(it, t_ctx, r_ctx)
        it.alert_bn = _alert_bn(it, t_ctx, r_ctx, as_of, last_live)
    return items


def _apply_crew_limits(conn, items: list[QueueItem], as_of: Optional[str]) -> None:
    """Crew-constrained recommendation (never dispatch): walk the queue in rank order and consume capacity."""
    crews = [dict(c) for c in conn.execute("SELECT * FROM crews")]
    busy = {r[0]: r[1] for r in conn.execute(
        "SELECT assignee, COUNT(*) FROM cases WHERE status IN ('assigned','acknowledged','in_progress') GROUP BY assignee")}
    for c in crews:
        on_shift = c["status"] == "available" and (as_of is None or c["shift_start"] <= as_of <= c["shift_end"])
        c["left"] = (c["max_jobs_per_shift"] or 1) - busy.get(c["crew_id"], 0) if on_shift else 0
    for it in items:
        if not it.recommended_crew or it.pattern in ("normal", "demand_surge"):
            continue
        need = it.recommended_crew
        match = next((c for c in crews if c["crew_type"] == need and c["left"] > 0), None)
        if match is None and need == "pressure_survey":  # verification can be done by an acoustic crew
            match = next((c for c in crews if c["crew_type"] == "acoustic_survey" and c["left"] > 0), None)
        if match:
            match["left"] -= 1
            it.recommended_crew = f"{match['crew_id']} ({match['crew_type']}) - suggestion, human assigns"
            it.factors.append(Factor(name="crew_available", contribution=0.0, weight=0.0,
                                     detail=f"{match['crew_id']} has capacity this shift"))
        else:
            alt = " or acoustic_survey" if need == "pressure_survey" else ""
            it.caveats.append(f"No {need}{alt} crew with capacity on shift at as-of time - schedule next shift")
            it.recommended_crew = f"{need} (none available now)"


def _explain(it: QueueItem, t: dict, r: dict) -> str:
    parts = [f"{it.dma_id} ({it.dma_name}) is ranked #{it.rank or '?'}: {it.pattern_label.lower()}."]
    if t.get("uplift") is not None:
        parts.append(f"Night flow {t['uplift']:+.0%} vs its own baseline; apparent loss "
                     f"{round(t['excess_loss']) + 0:+d} kL/day vs baseline.")
    if r.get("total"):
        parts.append(f"{r['total']} citizen reports in the last {REPORT_WINDOW_H:.0f} h ({r['unique']} unique).")
    parts.append(f"Confidence {it.confidence_band} ({it.confidence:.0%})" + (", human review required." if it.review_required else "."))
    parts.append(f"Next step: {it.next_step}.")
    return " ".join(parts)


def _alert_bn(it: QueueItem, t: dict, r: dict, as_of: Optional[str], last_live: Optional[str]) -> Optional[str]:
    if it.pattern in ("normal", "insufficient_data"):
        return None
    s = [f"{it.dma_name} ({it.dma_id}) এলাকায়"]
    if t.get("uplift") is not None and t["uplift"] > 0.05:
        s.append(f"রাতে পানির প্রবাহ নিজস্ব স্বাভাবিক মাত্রার চেয়ে {_bn(f"{abs(t['uplift']) * 100:.0f}")}% বেশি।")
    else:
        s.append("মিটারের তথ্যে অস্বাভাবিক কিছু দেখা যাচ্ছে না।")
    if r.get("total"):
        win_h = r.get("window_h", REPORT_WINDOW_H)
        s.append(f"গত {_bn(f'{win_h:.0f}')} ঘণ্টায় {_bn(r['total'])}টি অভিযোগ এসেছে (আলাদা {_bn(r['unique'])}টি)।")
    if it.freshness in CONF_CAP:
        lag = hours_between(as_of, last_live)
        if lag:
            s.append(f"পানির চাপের সেন্সর থেকে তথ্য {_bn(f'{lag * 60:.0f}')} মিনিট ধরে আসছে না।")
    s.append(f"তাই এই মূল্যায়নের ওপর আস্থা {BN_CONF[it.confidence_band]}।")
    step = BN_STEP.get(it.pattern)
    if step:
        s.append(f"পরবর্তী নিরাপদ পদক্ষেপ: {step}।")
    return " ".join(s)


def alert_bn_for_item(it: QueueItem, as_of: Optional[str]) -> Optional[str]:
    """Bangla public-alert sample for a queue item built by ANOTHER ranker (Member B's fusion leaves it empty).

    Uses only what the item already carries: night-flow uplift and report counts are read from its evidence
    notes, the feed gap from `rank_frozen_at`. Numbers that cannot be found are simply left out of the text."""
    notes = {e.label: (e.value, e.note or "") for e in it.evidence}
    t: dict = {}
    nf = notes.get("Night flow")
    base = re.search(r"baseline ([\d.]+)", nf[1]) if nf else None
    if nf and nf[0] is not None and base and float(base.group(1)) > 0:
        t["uplift"] = float(nf[0]) / float(base.group(1)) - 1.0
    r: dict = {}
    vol, ded = notes.get("Report volume"), notes.get("Report dedup")
    if vol and vol[0]:
        r["total"] = int(vol[0])
        win = re.search(r"last (\d+) h", vol[1])
        if win:
            r["window_h"] = float(win.group(1))
        uq = re.search(r"(\d+) unique messages", ded[1]) if ded else None
        r["unique"] = int(uq.group(1)) if uq else r["total"]
    return _alert_bn(it, t, r, as_of, it.rank_frozen_at)


def _bn(x: Any) -> str:
    return str(x).translate(BN_DIGITS)
