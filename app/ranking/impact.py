"""Role 4 - Impact ranker (Member B).

Answers "how much does it matter IF this is real?" for every DMA, as a multi-criteria score with a full
factor breakdown. It does NOT decide whether the problem is real - that is the evidence from Roles 1-3 and
the fusion policy; fusion combines the two.

  impact  = 0.5 * critical sites within 400 m + 0.5 * population (scaled across DMAs)
  urgency = mean(SLA pressure, work-order age) from Role 2
  size    = Role 1 excess loss (kL/day) / NRW_FULL_SCALE, shown to the user as a band (+/- 30%)
  score   = equal weights of impact, urgency and size  (weights live in FACTOR_WEIGHTS)

Output follows the team role shape (same as Roles 1-3). Rules confirmed with Member B are in
context/03_PLAN_AND_DECISIONS.md. Wording stays at "suspected / needs verification".
Never reads ground truth.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from app.roles.reports.mapping import haversine_m

ROLE = "impact"
VERSION = "impact_v1"

# ---- confirmed by Member B
SITE_WEIGHTS = {"hospital": 1.0, "clinic": 0.8, "school": 0.5}
SITE_RADIUS_M = 400.0
NRW_BAND = 0.30                                              # excess loss +/- 30 %
FACTOR_WEIGHTS = {"impact": 1 / 3, "urgency": 1 / 3, "size": 1 / 3}   # equal to start; tune here only

# ---- draft numbers (Claude's), flagged for confirmation
IMPACT_SPLIT = {"sites": 0.5, "population": 0.5}
NRW_FULL_SCALE_KL_DAY = 100.0                                # excess loss at which 'size' reaches 1.0

LOSS_PATTERNS = {"suspected_physical_loss", "suspected_loss_with_demand_surge"}

JOB_TEXT = {
    "acoustic_survey": "Acoustic survey to verify a suspected loss before any excavation",
    "meter_audit": "Meter audit / NRW analyst review of a suspected billing artifact",
    "field_verification": "Field verification of citizen reports before any repair crew is sent",
}


def job_for(r1: dict | None, r3: dict | None) -> str | None:
    """Next-step job by pattern (confirmed): loss -> acoustic survey, artifact -> meter audit, reports only -> verification."""
    if r1:
        d = r1.get("details", {})
        if d.get("billing_artifact") or r1.get("pattern") == "billing_artifact":
            return "meter_audit"
        if r1.get("pattern") in LOSS_PATTERNS or d.get("suspected_loss"):
            return "acoustic_survey"
    if r3 and r3.get("details", {}).get("supply_issues", 0) >= 1:
        return "field_verification"
    return None


def _sites(conn: sqlite3.Connection, dma_id: str, centroid: tuple[float, float], r3: dict | None):
    ref = [("DMA centre", centroid)]
    for i in (r3 or {}).get("details", {}).get("issues", []) or []:
        if i.get("center"):
            ref.append((f"report issue {i['issue_id']}", tuple(i["center"])))
    found, score = [], 0.0
    for s in conn.execute("SELECT site_id, name, site_type, lat, lon FROM critical_sites WHERE dma_id = ?", (dma_id,)):
        if s["lat"] is None or s["lon"] is None:
            continue                                   # a site without coordinates cannot be placed
        dist, near = min((haversine_m(s["lat"], s["lon"], p[0], p[1]), name) for name, p in ref)
        if dist <= SITE_RADIUS_M:
            w = SITE_WEIGHTS.get(s["site_type"], 0.3)
            score += w
            found.append({"site_id": s["site_id"], "name": s["name"], "type": s["site_type"],
                          "distance_m": round(dist), "near": near, "weight": w})
    return found, min(1.0, score)


def assess_dma(conn: sqlite3.Connection, dma_id: str, r1: dict | None, r2: dict | None, r3: dict | None,
               as_of: str, max_pop: float) -> dict[str, Any]:
    dma = conn.execute("SELECT * FROM dma_master WHERE dma_id = ?", (dma_id,)).fetchone()
    centroid = (dma["centroid_lat"], dma["centroid_lon"])
    ev: list[dict[str, Any]] = []

    # ---- impact: critical sites + population
    sites, sites_score = _sites(conn, dma_id, centroid, r3)
    pop = dma["population_est"] or 0
    pop_score = pop / max_pop if max_pop else 0.0
    impact = IMPACT_SPLIT["sites"] * sites_score + IMPACT_SPLIT["population"] * pop_score
    if sites:
        kinds = ", ".join(f"{s['type']} ({s['distance_m']} m)" for s in sites)
        ev.append({"code": "critical_sites", "value": len(sites),
                   "text": f"{len(sites)} critical site(s) within {SITE_RADIUS_M:g} m: {kinds}."})
    else:
        ev.append({"code": "no_critical_sites", "text": f"No critical site within {SITE_RADIUS_M:g} m."})
    ev.append({"code": "population", "value": pop,
               "text": f"About {pop:,} people live in this DMA ({pop_score:.0%} of the largest DMA)."})

    # ---- size: NRW band from Role 1
    band, size = None, 0.0
    if r1:
        d = r1["details"]
        excess = d.get("excess_loss_kl_day") or 0.0
        if d.get("billing_artifact") or r1.get("pattern") == "billing_artifact":
            ev.append({"code": "artifact_no_loss", "text": "Pattern looks like a billing artifact, so no physical loss is counted."})
        elif excess > 0 and (r1.get("pattern") in LOSS_PATTERNS or d.get("suspected_loss")):
            band = [round(excess * (1 - NRW_BAND), 1), round(excess * (1 + NRW_BAND), 1)]
            size = min(1.0, excess / NRW_FULL_SCALE_KL_DAY)
            ev.append({"code": "nrw_band", "value": excess,
                       "text": f"Suspected loss of about {excess:.0f} kL/day (band {band[0]:g}-{band[1]:g} kL/day, "
                               f"+/-{NRW_BAND:.0%}); needs verification."})
        else:
            ev.append({"code": "no_loss_estimate", "text": "No loss estimate: Role 1 sees no unusual loss pattern."})
    else:
        ev.append({"code": "no_role1", "text": "Role 1 output missing: loss size unknown."})

    # ---- urgency: SLA + work-order age from Role 2
    urgency = 0.0
    if r2:
        c = r2["details"]
        urgency = (c.get("sla_component", 0.0) + c.get("work_order_component", 0.0)) / 2
        for w in c.get("open_work_orders", []):
            sla = w["sla_hours_left"]
            sla_txt = "" if sla is None else (f", SLA {sla:g} h left" if sla > 0 else f", SLA overdue by {-sla:g} h")
            ev.append({"code": "open_work_order", "value": w["age_days"],
                       "text": f"{w['wo_id']} ({w['type']}) open {w['age_days']:g} days{sla_txt}; owner {w['owner']}."})
    else:
        ev.append({"code": "no_role2", "text": "Role 2 output missing: urgency unknown."})

    factors = {"impact": round(impact, 3), "urgency": round(urgency, 3), "size": round(size, 3)}
    score = sum(FACTOR_WEIGHTS[k] * v for k, v in factors.items())

    job = job_for(r1, r3)
    if job:
        ev.append({"code": "next_step", "text": f"Suggested next step: {JOB_TEXT[job]}. A person decides and dispatches."})

    conf = (r1["confidence"] if r1 else 0.5)
    if band is None and job == "acoustic_survey":
        conf = min(conf, 0.6)
    return {"dma_id": dma_id, "role": ROLE, "version": VERSION, "as_of": as_of, "score": round(score, 3),
            "evidence": ev, "freshness": (r2 or r1 or {}).get("freshness", "unknown"), "confidence": round(conf, 2),
            "details": {"factors": factors, "weights": dict(FACTOR_WEIGHTS), "impact_split": dict(IMPACT_SPLIT),
                        "sites": sites, "sites_score": round(sites_score, 3), "population": pop,
                        "population_score": round(pop_score, 3), "nrw_band_kl_day": band,
                        "job": job, "job_text": JOB_TEXT.get(job), "meaning": "consequence if real (not proof)"}}


def run(conn: sqlite3.Connection, r1: list | None = None, r2: list | None = None, r3: list | None = None,
        as_of: str | None = None) -> list[dict[str, Any]]:
    """Role 4 output for every DMA, highest score first. Pass pre-computed role outputs to avoid recomputing."""
    from app.ingest.scenarios import get_as_of
    from app.roles import hydraulic, temporal
    from app.roles.reports import role3
    as_of = as_of or get_as_of(conn)
    by = lambda rows: {o["dma_id"]: o for o in (rows or [])}      # noqa: E731
    r1 = by(r1 if r1 is not None else temporal.run(conn))
    r2 = by(r2 if r2 is not None else hydraulic.run(conn, as_of))
    r3 = by(r3 if r3 is not None else role3.run(conn, as_of))
    pops = [r[0] or 0 for r in conn.execute("SELECT population_est FROM dma_master")]
    max_pop = max(pops) if pops else 0
    dmas = [r[0] for r in conn.execute("SELECT dma_id FROM dma_master ORDER BY dma_id")]
    out = [assess_dma(conn, d, r1.get(d), r2.get(d), r3.get(d), as_of, max_pop) for d in dmas]
    return sorted(out, key=lambda o: (-o["score"], o["dma_id"]))
