"""Fusion policy (Member B): combines Roles 1-4 into one decision per DMA.

It is a readable RULES layer on purpose: every decision lists the rules that fired, the alternatives it
considered, its caveats and what a human still has to decide. It never dispatches anything.

  evidence = 0.6*Role1 + 0.2*Role2 + 0.2*Role3        (weights renormalised over the roles that are available)
  priority = evidence * (0.4 + 0.6 * Role4)           (Role4 = consequence if real; 0.5 when missing)
  confidence = weighted mean of role confidences, then caps/penalties:
      stale sensor <= 0.6, offline sensor <= 0.35, each missing role -0.15, conflicting signals -0.2
  review_required when confidence < 0.5 or a rule demands a person's look.

Rule numbers were confirmed with Member B (context/03_PLAN_AND_DECISIONS.md); they are judgment defaults.
Never reads ground truth. Wording stays at "suspected / needs verification / unusual pattern".
"""
from __future__ import annotations

import math
import sqlite3
from typing import Any, Callable

from app.ranking import crews, impact

POLICY_VERSION = "fusion_v1"

# ---- confirmed by Member B
EVIDENCE_WEIGHTS = {"temporal": 0.6, "hydraulic": 0.2, "reports": 0.2}
CONSEQUENCE_MIX = (0.4, 0.6)              # priority = evidence * (a + b * impact)
STALE_CAP, OFFLINE_CAP = 0.6, 0.35
MISSING_ROLE_PENALTY, CONFLICT_PENALTY = 0.15, 0.20
REVIEW_BELOW = 0.5

# ---- draft numbers (Claude's), flagged for confirmation
REPORT_SPIKE_SCORE = 0.3                  # Role 3 score from which reports count as a 'spike' for the conflict rule
DEMAND_ONLY_CAP = 0.6                     # 'medium' confidence for a demand surge without a loss
LOSS_AND_DEMAND_CAP = 0.8                 # 'medium-high' for a leak mixed with a demand surge
REPORT_ONLY_CAP = 0.6                      # confirmed by user: citizen reports alone (no support from Roles 1-2) never exceed this confidence
FALLBACK_WEIGHTS = (0.7, 0.3)                # (SLA urgency, critical-site share) of the fallback ranker
ACTION_MIN_PRIORITY = 0.1                 # below this an item stays on the watch list

LOSS_PATTERNS = {"suspected_physical_loss", "suspected_loss_with_demand_surge"}
ROLE_NAMES = ("temporal", "hydraulic", "reports", "impact")


# ------------------------------------------------------------------ calling the roles safely
def _temporal(conn, as_of, **_):
    from app.roles import temporal
    return temporal.run(conn, as_of)


def _hydraulic(conn, as_of, **_):
    from app.roles import hydraulic
    return hydraulic.run(conn, as_of)


def _reports(conn, as_of, **_):
    from app.roles.reports import role3
    return role3.run(conn, as_of)


def _impact(conn, as_of, temporal=None, hydraulic=None, reports=None, **_):
    # [] (not None) tells Role 4 "that role has no data" so it does not recompute it
    return impact.run(conn, temporal or [], hydraulic or [], reports or [], as_of)


ROLE_FUNCS: dict[str, Callable[..., list]] = {
    "temporal": _temporal, "hydraulic": _hydraulic, "reports": _reports, "impact": _impact}


def _call_roles(conn, as_of, disabled) -> tuple[dict[str, dict], dict[str, dict]]:
    outputs: dict[str, dict] = {}
    status: dict[str, dict] = {}
    rows: dict[str, list] = {}
    for name in ROLE_NAMES:
        if name in disabled:
            status[name] = {"ok": False, "error": "switched off (resilience demo)"}
            rows[name] = []
        else:
            try:
                rows[name] = ROLE_FUNCS[name](conn, as_of, **{k: v for k, v in rows.items()})
                status[name] = {"ok": True, "error": None}
            except Exception as exc:        # a failing role must never take the platform down
                rows[name] = []
                status[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        outputs[name] = {o["dma_id"]: o for o in rows[name]}
    return outputs, status


# ------------------------------------------------------------------ helpers
def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _fallback_priority(conn, dma_id: str, as_of: str) -> float:
    """Simple transparent ranker used when roles are missing: SLA, work-order age, critical sites (plain SQL)."""
    wo = conn.execute("SELECT opened_at, sla_hours_remaining FROM work_orders WHERE dma_id = ? AND status NOT IN "
                      "('closed','resolved','cancelled')", (dma_id,)).fetchall()
    urgency = 0.0
    for w in wo:
        sla = w["sla_hours_remaining"]
        sla_s = 0.2 if sla is None else 1.0 if sla <= 24 else 0.8 if sla <= 48 else 0.5 if sla <= 72 else 0.2
        urgency = max(urgency, sla_s)
    sites = conn.execute("SELECT COUNT(*) FROM critical_sites WHERE dma_id = ?", (dma_id,)).fetchone()[0]
    return round(FALLBACK_WEIGHTS[0] * urgency + FALLBACK_WEIGHTS[1] * min(1.0, sites / 2), 3)


def _closed_after_repair(conn, dma_id: str, as_of: str) -> dict | None:
    r = conn.execute("SELECT wo_id, closed_at, resolution_code FROM work_orders WHERE dma_id = ? AND status = 'closed' "
                     "AND closed_at IS NOT NULL AND closed_at <= ? AND resolution_code LIKE '%repaired' "
                     "ORDER BY closed_at DESC LIMIT 1", (dma_id, as_of)).fetchone()
    return dict(r) if r else None


def _open_wo(conn, dma_id: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM work_orders WHERE dma_id = ? AND status NOT IN "
                        "('closed','resolved','cancelled')", (dma_id,)).fetchone()[0]


def _area_bn(conn: sqlite3.Connection, dma_id: str) -> str | None:
    """First Bangla alias of the DMA's landmark in the gazetteer (stored data, e.g. বেড়িবাঁধ), if any."""
    try:
        for row in conn.execute("SELECT aliases FROM landmark_gazetteer WHERE dma_id = ?", (dma_id,)):
            for alias in row[0].split("|"):
                if any("ঀ" <= ch <= "৿" for ch in alias):
                    return alias.strip()
    except sqlite3.Error:
        pass
    return None


def _load_snapshots(conn: sqlite3.Connection) -> dict[str, dict]:
    """Last live priority per DMA, written by the API while a feed is live (table rank_snapshot). {} if absent."""
    out: dict[str, dict] = {}
    try:
        for r in conn.execute("SELECT dma_id, priority_score, rank, as_of FROM rank_snapshot"):
            try:
                value = float(r[1])
            except (TypeError, ValueError):
                continue                                # not a number: ignore this snapshot
            if math.isfinite(value):
                out[r[0]] = {"priority_score": max(0.0, min(1.0, value)), "rank": r[2], "as_of": r[3]}
    except sqlite3.Error:
        return {}
    return out


# ------------------------------------------------------------------ per-DMA decision
def decide_dma(conn: sqlite3.Connection, dma: dict, roles: dict[str, dict | None], as_of: str,
               global_status: str | None = None, snapshots: dict[str, dict] | None = None) -> dict[str, Any]:
    dma_id = dma["dma_id"]
    r1, r2, r3, r4 = (roles.get(n) for n in ROLE_NAMES)
    used = [n for n in ROLE_NAMES if roles.get(n)]
    missing = [n for n in ROLE_NAMES if not roles.get(n)]
    rules: list[str] = []
    caveats: list[str] = []
    alts: list[dict[str, str]] = []
    narrative: list[str] = []
    causes: list[dict[str, Any]] = []
    review: list[str] = []
    ev_lines: list[dict[str, Any]] = []
    for n in ("temporal", "hydraulic", "reports", "impact"):
        if roles.get(n):
            for e in roles[n]["evidence"]:
                ev_lines.append({"role": n, "code": e["code"], "text": e["text"], "value": e.get("value")})

    # ---- evidence score and confidence from the roles that exist
    w = {n: EVIDENCE_WEIGHTS[n] for n in EVIDENCE_WEIGHTS if roles.get(n)}
    tot = sum(w.values())
    evidence = sum(w[n] * roles[n]["score"] for n in w) / tot if tot else 0.0
    conf = sum(w[n] * roles[n]["confidence"] for n in w) / tot if tot else 0.3
    consequence = r4["score"] if r4 else 0.5
    d1 = r1["details"] if r1 else {}
    pattern = (r1 or {}).get("pattern", "unknown")
    sensor = (r2["details"]["sensor"] if r2 else {}) or {}
    fresh = (r2 or {}).get("freshness", "unknown")
    last_live = sensor.get("last_live_at")
    rep = r3["details"] if r3 else {}
    report_spike = bool(r3) and rep.get("supply_issues", 0) >= 1 and (
        rep.get("burst", {}).get("burst") or r3["score"] >= REPORT_SPIKE_SCORE)
    job = (r4 or {}).get("details", {}).get("job") or impact.job_for(r1, r3)
    out_pattern = "unknown" if not r1 else pattern
    active = True
    frozen_at = None
    conflict = False

    # ---- rule: closed case and metrics back to normal (scenario E)
    closed = _closed_after_repair(conn, dma_id, as_of)
    if closed and pattern in ("normal", "watch", "demand_surge") and not report_spike and not _open_wo(conn, dma_id):
        rules.append("case_closed_metrics_normal")
        active, out_pattern, job = False, "resolved", None
        evidence = 0.0
        narrative.append(f"{closed['wo_id']} was closed on {closed['closed_at']} ({closed['resolution_code']}) and the "
                         "DMA metrics are back to their usual range. Case closed; kept in the audit history.")
        caveats.append("Keep watching the next readings to confirm the recovery.")

    # ---- rule: billing artifact (scenario A)
    elif pattern == "billing_artifact" or d1.get("billing_artifact"):
        rules.append("billing_artifact_suppresses_leak")
        out_pattern, job = "billing_artifact", "meter_audit"
        narrative.append("Metered consumption jumped while inflow stayed flat, so the apparent loss turned negative. "
                         "This looks like a billing artifact, not a leak; the leak signal is suppressed.")
        alts.append({"option": "physical leak", "status": "not supported",
                     "why": f"apparent loss is {d1.get('apparent_loss_kl')} kL (negative), night flow is not above its baseline"})
        alts.append({"option": "meter error", "status": "open", "why": "a meter audit can confirm"})
        caveats.append("Possible false positive: billing-cycle consumption spike.")

    # ---- rule: leak together with a demand surge (scenario D)
    elif pattern == "suspected_loss_with_demand_surge":
        rules.append("loss_with_demand_surge_multi_cause")
        out_pattern = pattern
        conf = min(conf, LOSS_AND_DEMAND_CAP)
        excess = d1.get("excess_loss_kl_day")
        causes = [{"cause": "suspected physical loss",
                   "basis": f"night flow {d1.get('night_flow_kl_h')} kL/h vs baseline {d1.get('night_baseline')}; "
                            f"excess loss about {excess} kL/day"},
                  {"cause": "demand surge (heat)",
                   "basis": "billed consumption and inflow both rose; a surge raises use but not the night-flow baseline"}]
        narrative.append("Two causes are active at the same time: a suspected physical loss (night flow and apparent loss "
                         "are above the DMA's own baseline) and a demand surge. The surge does not explain the night-flow rise.")
        alts.append({"option": "demand surge only", "status": "not enough",
                     "why": "a surge alone would leave night flow flat, but it is above baseline"})

    # ---- rule: demand surge only
    elif pattern == "demand_surge":
        rules.append("demand_surge_not_a_leak")
        out_pattern, job = pattern, None
        conf = min(conf, DEMAND_ONLY_CAP)
        narrative.append("Billed consumption and inflow rose together while night flow stayed flat: a demand surge (heat), not a leak.")
        alts.append({"option": "physical leak", "status": "not supported", "why": "night flow and apparent loss are flat"})

    # ---- rule: reports spike but meters are flat (scenario B)
    elif report_spike and pattern in ("normal", "watch", "unknown") and fresh != "offline":
        rules.append("reports_without_hydraulic_support_verify_first")
        out_pattern, job, conflict = "report_driven_suspicion", "field_verification", True
        evidence = 0.5 * (r3["score"])
        review.append("citizen reports are not backed by night-flow or inflow signals")
        kinds = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in rep.get("severity", {}).items())
        unclear = rep.get("unclear_reports", 0)
        narrative.append(f"{rep.get('total_reports')} reports -> {rep.get('unique_messages')} unique messages "
                         f"(echo ratio {rep.get('echo_ratio')}) -> {len(rep.get('severity', {}))} kinds of complaint ({kinds}) "
                         f"-> {rep.get('supply_issues')} supply issue(s)"
                         + (f"; {unclear} unclear report(s) are not counted" if unclear else "")
                         + ". The DMA's night flow and inflow are in their usual range, so verification comes first "
                           "and hydraulic confidence is not raised.")
        alts.append({"option": "physical leak", "status": "not supported", "why": "night flow and apparent loss are at baseline"})
        alts.append({"option": "viral / repeated posts", "status": "possible",
                     "why": f"echo ratio {rep.get('echo_ratio')}, {rep.get('social_share', 0):.0%} social media"})
        alts.append({"option": "local plumbing or building tank problem", "status": "open", "why": "only a field visit can tell"})
        caveats.append("Reports alone are not proof of a physical loss.")

    # ---- rule: suspected loss, supported (or not contradicted)
    elif pattern in LOSS_PATTERNS:
        support = []
        if r2 and r2["details"].get("pressure_events"):
            support.append("pressure event")
        if r2 and r2["details"].get("open_work_orders"):
            support.append("open work order")
        if report_spike or (r3 and rep.get("supply_issues", 0) >= 1):
            support.append("citizen reports")
        rules.append("loss_corroborated" if support else "loss_single_source")
        narrative.append("Night flow and apparent loss are above this DMA's own baseline: a suspected physical loss. "
                         + (f"Other signals agree: {', '.join(support)}." if support else "No other signal confirms it yet."))
        alts.append({"option": "billing artifact", "status": "not supported",
                     "why": "inflow also rose and apparent loss is positive; no billing_batch flag"})
        alts.append({"option": "demand surge", "status": "not supported", "why": "night flow is above baseline, not flat"})
        if not support:
            conf = min(conf, 0.7)
            caveats.append("Single-source signal: verify before any excavation.")
    elif not r1:
        narrative.append("The loss pattern is unknown because the temporal role is unavailable.")
    else:
        narrative.append("No unusual loss pattern at the moment.")

    # ---- rule: pressure feed stale / offline (scenario C)
    if fresh in ("stale", "offline"):
        rules.append(f"pressure_feed_{fresh}")
        conf = min(conf, STALE_CAP if fresh == "stale" else OFFLINE_CAP)
        frozen_at = last_live
        review.append(f"pressure feed is {fresh}")
        caveats.append(f"Pressure feed {fresh} (last live {last_live}); rank uses the last known readings. "
                       "Confidence is capped and nothing is dispatched automatically.")
    elif fresh == "unknown" and r2:
        caveats.append("No pressure sensor data for this DMA.")

    # ---- rule: conflicting signals
    if conflict:
        conf -= CONFLICT_PENALTY

    # ---- rule: roles missing -> fuse the rest, say what is missing, fall back if needed
    fallback = False
    if missing:
        rules.append("role_unavailable:" + ",".join(missing))
        conf -= MISSING_ROLE_PENALTY * len(missing)
        review.append("role(s) unavailable: " + ", ".join(missing))
        caveats.append("Missing role(s): " + ", ".join(missing) + ". The remaining roles were fused.")
        if "temporal" in missing or len(missing) >= 2:
            fallback = True
            rules.append("fallback_ranker")
            caveats.append("Fallback ranker in use (SLA, work-order age, critical sites). Manual review needed.")

    if global_status == "degraded":
        caveats.append("Platform ingest is in degraded mode.")

    if out_pattern == "report_driven_suspicion" and REPORT_ONLY_CAP is not None:
        if conf > REPORT_ONLY_CAP:
            caveats.append(f"Confidence capped at {REPORT_ONLY_CAP}: only citizen reports support this, "
                           "and the meters and sensors show nothing unusual. Verify in the field first.")
        conf = min(conf, REPORT_ONLY_CAP)
    conf = round(_clamp(conf, 0.1, 0.95), 2)
    if conf < REVIEW_BELOW:
        review.append(f"confidence {conf} is below {REVIEW_BELOW}")
    if fallback:
        priority = _fallback_priority(conn, dma_id, as_of)
    else:
        priority = round(evidence * (CONSEQUENCE_MIX[0] + CONSEQUENCE_MIX[1] * consequence), 4) if active else 0.0
    # a billing artifact always keeps its meter-audit suggestion (cheap, done by a different team), even at low priority
    # rank freeze (agreed option b): a stale / offline DMA keeps the priority it had while its feed was live
    snap = (snapshots or {}).get(dma_id)
    held = bool(snap) and active and not fallback and fresh in ("stale", "offline") and out_pattern != "resolved"
    if held:
        priority = round(float(snap["priority_score"]), 4)
        rules.append("rank_held_from_snapshot")
        caveats.append(f"Rank held at its last live value (priority {priority:.2f}, snapshot taken {snap['as_of']}); "
                       "newer readings do not move it until the feed is live again.")
    actionable = active and job is not None and (priority >= ACTION_MIN_PRIORITY or out_pattern == "billing_artifact")

    nf, base = d1.get("night_flow_kl_h"), d1.get("night_baseline")
    r4d = (r4 or {}).get("details", {})
    facts = {
        "area_bn": _area_bn(conn, dma_id), "dma_name": dma.get("name"),
        "night_flow_kl_h": nf, "night_baseline": base,
        "night_pct": round((nf / base - 1) * 100) if nf and base else None,
        "excess_loss_kl_day": d1.get("excess_loss_kl_day"), "apparent_loss_kl": d1.get("apparent_loss_kl"),
        "reports": ({"total": rep.get("total_reports"), "unique": rep.get("unique_messages"),
                     "echo_ratio": rep.get("echo_ratio"), "supply_issues": rep.get("supply_issues"),
                     "unclear": rep.get("unclear_reports"), "severity": rep.get("severity", {}),
                     "burst": rep.get("burst", {}).get("burst"), "span_minutes": rep.get("span_minutes")}
                    if r3 and rep.get("total_reports") else None),
        "sensor": {"status": fresh, "last_live_at": last_live, "hours_since_live": sensor.get("hours_since_live"),
                   "cap": STALE_CAP if fresh == "stale" else OFFLINE_CAP if fresh == "offline" else None,
                   "held_from_snapshot": held, "snapshot_taken_at": snap["as_of"] if held else None},
        "nrw_band": r4d.get("nrw_band_kl_day"),
        "sites": [(s["type"], s["distance_m"]) for s in r4d.get("sites", [])],
        "population": r4d.get("population"),
        "work_orders": [(w["wo_id"], w["age_days"], w["sla_hours_left"]) for w in
                        (r2["details"].get("open_work_orders", []) if r2 else [])],
    }

    return {"dma_id": dma_id, "name": dma.get("name"), "priority": round(priority, 4), "evidence_score": round(evidence, 4),
            "consequence": round(consequence, 4), "confidence": conf, "review_required": bool(review),
            "review_reasons": review, "pattern": out_pattern, "narrative": narrative, "causes": causes,
            "next_step": {"job": job, "text": impact.JOB_TEXT.get(job) if job else None},
            "caveats": caveats, "alternatives": alts, "roles_used": used, "roles_missing": missing,
            "fallback_used": fallback, "rank_frozen_at": frozen_at, "rules_fired": rules, "active": active,
            "actionable": actionable, "auto_dispatch": False,
            "human_decides": ["whether to send the suggested crew", "whether to treat this as a false positive",
                              "whether to escalate"],
            "roles": {n: ({"score": roles[n]["score"], "confidence": roles[n]["confidence"],
                           "freshness": roles[n]["freshness"], "pattern": roles[n].get("pattern")}
                          if roles.get(n) else None) for n in ROLE_NAMES},
            "factor_parts": {"evidence_weights": {n: round(w[n] / tot, 4) for n in w} if tot else {},
                             "role_scores": {n: roles[n]["score"] for n in w}, "consequence_mix": CONSEQUENCE_MIX},
            "evidence": ev_lines, "facts": facts, "policy_version": POLICY_VERSION, "as_of": as_of}


# ------------------------------------------------------------------ whole platform
def run(conn: sqlite3.Connection, as_of: str | None = None, disabled_roles: tuple[str, ...] = ()) -> dict[str, Any]:
    """Fuse all roles for every DMA, rank, and suggest crew assignments (never dispatching)."""
    from app.ingest.db import get_state
    from app.ingest.scenarios import get_as_of
    as_of = as_of or get_as_of(conn)
    outputs, status = _call_roles(conn, as_of, set(disabled_roles))
    global_status = get_state(conn, "global_ingest_status")
    snapshots = _load_snapshots(conn)
    items = []
    for d in conn.execute("SELECT dma_id, name FROM dma_master ORDER BY dma_id"):
        roles = {n: outputs[n].get(d["dma_id"]) for n in ROLE_NAMES}
        items.append(decide_dma(conn, dict(d), roles, as_of, global_status, snapshots))
    live = sorted((i for i in items if i["active"]), key=lambda i: (-i["priority"], -i["confidence"], i["dma_id"]))
    for n, i in enumerate(live, 1):
        i["rank"] = n
    closed = [dict(i, rank=None) for i in items if not i["active"]]
    cands = [{"dma_id": i["dma_id"], "job": i["next_step"]["job"], "priority": i["priority"]}
             for i in live if i["actionable"]]
    schedule = crews.schedule(cands, crews.crews_on_shift(conn, as_of))
    by_id = {i["dma_id"]: i for i in live}
    for a in schedule["assigned"]:
        a["review_required"] = by_id[a["dma_id"]]["review_required"]
    degraded = global_status == "degraded" or any(not s["ok"] for s in status.values()) or any(
        i["rank_frozen_at"] for i in live)
    banner = None
    if degraded:
        bits = []
        if global_status == "degraded":
            bits.append("platform ingest is degraded")
        bits += [f"{n} unavailable" for n, s in status.items() if not s["ok"]]
        frozen = [f"{i['dma_id']} (last live {i['rank_frozen_at']})" for i in live if i["rank_frozen_at"]]
        if frozen:
            bits.append("pressure data not current for " + ", ".join(frozen))
        banner = "Degraded mode: " + "; ".join(bits) + ". Confidence is lowered; a person must review before any dispatch."
    return {"policy_version": POLICY_VERSION, "as_of": as_of, "global_ingest_status": global_status,
            "degraded": degraded, "banner": banner, "roles_status": status, "queue": live, "closed": closed,
            "schedule": schedule, "auto_dispatch": False}
