"""Role 3 - Citizen reports (Member B).

Per DMA, turns raw reports into: unique messages (echo), ONE supply issue per place (split when
coordinates put reports more than 400 m apart), channel mix, and a burst flag.
Output follows the team role shape (same as Role 1 / Role 2):
  {dma_id, role, version, as_of, score 0..1, evidence[{code, text, ...}], freshness, confidence, details}

Rules confirmed with Member B (see context/03_PLAN_AND_DECISIONS.md):
  - location first: everything is grouped by DMA; nothing is merged across DMAs
  - duplicate_of is trusted only when both reports map to the same DMA (otherwise: not merged, flagged)
  - no_water / low_pressure / vague = ONE supply issue per DMA (vague counts with lower weight);
    waterlogging, mixed and keyword-less reports are 'unclear' and are not supply evidence
  - coordinates: supply reports more than 400 m apart become separate issues
  - location only known to DMA level -> the evidence says the number of leaks is unknown
  - burst = 5+ reports within 30 minutes; normal rate default 1 report per 6 h per DMA (placeholder)
Never reads ground truth. Wording stays at "suspected / unusual".
"""
from __future__ import annotations

import math
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from .dedup import group_messages, parse_ts
from .lexicon import LEXICON_STATUS
from .mapping import Gazetteer, haversine_m
from .model_classifier import classify_many
from .pipeline import CleanedReport, clean_reports

ROLE = "reports"
VERSION = "reports_v1"


@dataclass(frozen=True)
class Params:
    window_minutes: float = 30          # burst + duplicate time window (confirmed)
    burst_min_reports: int = 5          # confirmed
    normal_rate_per_hour: float = 1 / 6  # confirmed placeholder; replace with Member A's generated history
    split_distance_m: float = 400.0     # confirmed
    sim_threshold: float = 0.8          # wording similarity; tune on scenario B
    lookback_hours: float = 24          # reports older than this are not "current"  (draft, to confirm)
    fresh_hours: float = 6              # newest report older than this -> freshness 'stale' (draft, to confirm)


PARAMS = Params()


# ------------------------------------------------------------------ loading
def _ts_ok(ts) -> bool:
    try:
        parse_ts(ts)
        return True
    except (TypeError, ValueError, AttributeError):
        return False


def load_reports(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT report_id, ts, channel, text, language, landmark, dma_id_hint, lat, lon, duplicate_of "
        "FROM citizen_reports ORDER BY ts, report_id")]


# ------------------------------------------------------------------ helpers
def _issues(supply: list[CleanedReport], split_m: float) -> tuple[list[dict], list[CleanedReport]]:
    """Cluster supply reports that have coordinates (single linkage <= split_m).

    Returns (issues, reports_without_coordinates). With no coordinates at all there is ONE
    DMA-level issue. If exactly one coordinate cluster exists, reports without coordinates join it
    (assumed same place); with 2+ clusters they stay unlocated (we cannot tell which issue they belong to).
    """
    located = [r for r in supply if r.lat is not None and r.lon is not None]
    unlocated = [r for r in supply if r.lat is None or r.lon is None]
    if not located:
        return ([{"issue_id": 1, "precision": "dma", "reports": [r.report_id for r in supply]}] if supply else []), unlocated
    parent = list(range(len(located)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(located)):
        for j in range(i + 1, len(located)):
            if haversine_m(located[i].lat, located[i].lon, located[j].lat, located[j].lon) <= split_m:
                parent[find(i)] = find(j)
    comps: dict[int, list[CleanedReport]] = {}
    for i, r in enumerate(located):
        comps.setdefault(find(i), []).append(r)
    clusters = sorted(comps.values(), key=lambda c: -len(c))
    issues = []
    for n, c in enumerate(clusters, 1):
        issues.append({"issue_id": n, "precision": "coordinates", "reports": [r.report_id for r in c],
                       "center": [round(sum(r.lat for r in c) / len(c), 5), round(sum(r.lon for r in c) / len(c), 5)]})
    if len(clusters) == 1 and unlocated:
        issues[0]["reports"] += [r.report_id for r in unlocated]
        issues[0]["precision"] = "coordinates_partial"
        issues[0]["assumed_same_place"] = len(unlocated)   # joined without coordinates
        unlocated = []
    return issues, unlocated


def _burst(rs: list[CleanedReport], p: Params, normal_rate: float | None = None) -> dict[str, Any]:
    times = sorted(parse_ts(r.ts) for r in rs)
    best, best_i, j = 0, 0, 0
    win = timedelta(minutes=p.window_minutes)
    for i, t in enumerate(times):
        while times[j] < t - win:
            j += 1
        if i - j + 1 > best:
            best, best_i = i - j + 1, j
    rate = best / (p.window_minutes / 60) if best else 0.0
    return {"max_in_window": best, "window_minutes": p.window_minutes, "burst": best >= p.burst_min_reports,
            "window_start": times[best_i].isoformat().replace("+00:00", "Z") if best else None,
            "rate_per_hour": round(rate, 2),
            "normal_rate_per_hour": round(normal_rate or p.normal_rate_per_hour, 4),
            "rate_source": "history" if normal_rate else "default",
            "rate_vs_normal": round(rate / (normal_rate or p.normal_rate_per_hour), 1) if best else 0.0}


def _empty(dma_id: str, as_of: str, why: str, before_repair: int = 0) -> dict[str, Any]:
    return {"dma_id": dma_id, "role": ROLE, "version": VERSION, "as_of": as_of, "score": 0.0,
            "evidence": [{"code": "no_recent_reports", "text": why}], "freshness": "none", "confidence": 0.5,
            "details": {"total_reports": 0, "reports_before_repair": before_repair, "lexicon_status": LEXICON_STATUS}}


def _normal_rates(conn: sqlite3.Connection, p: Params = PARAMS) -> dict[str, float]:
    """Usual reports per hour for every DMA from the generated report history (Member A); {} when unavailable."""
    try:
        from app.ingest.report_history import normal_report_rates
        have = {row[0] for row in conn.execute("SELECT DISTINCT dma_id FROM report_history")}
        # a DMA without history gets no entry, so it is labelled 'default' (A's function would silently return the default)
        return {d: v for d, v in normal_report_rates(conn, default=p.normal_rate_per_hour).items() if d in have}
    except Exception:
        return {}


# ------------------------------------------------------------------ assessment
def assess_dma(dma_id: str, reports: list[CleanedReport], all_by_id: dict[str, CleanedReport], gaz: Gazetteer,
               as_of: str, p: Params = PARAMS, repaired_at: str | None = None,
               normal_rate: float | None = None) -> dict[str, Any]:
    now = parse_ts(as_of)
    since = now - timedelta(hours=p.lookback_hours)
    rs = [r for r in reports if r.dma_id == dma_id and since <= parse_ts(r.ts) <= now]
    # reports sent before a completed repair describe the old problem, not the current one
    before_repair = 0
    if repaired_at:
        keep = [r for r in rs if parse_ts(r.ts) > parse_ts(repaired_at)]
        before_repair, rs = len(rs) - len(keep), keep
    if not rs:
        why = f"No reports mapped to this DMA in the last {p.lookback_hours:g} h."
        if before_repair:
            why = (f"{before_repair} report(s) were sent before the repair closed at {repaired_at}; "
                   "they describe the old problem and are not counted.")
        return _empty(dma_id, as_of, why, before_repair)

    cls_list, cls_status = classify_many([r.text_raw for r in rs])
    cls = {r.report_id: c for r, c in zip(rs, cls_list)}
    dd = group_messages(rs, all_by_id, {dma_id: gaz.place_tokens(dma_id)}, p.window_minutes, p.sim_threshold)
    n_total, n_unique = len(rs), len(dd.groups)
    echo = round(1 - n_unique / n_total, 3)

    supply = [r for r in rs if cls[r.report_id].kind == "supply"]
    unclear = [r for r in rs if cls[r.report_id].kind == "unclear"]
    sev = Counter(cls[r.report_id].subtype for r in supply)
    unclear_why = Counter(cls[r.report_id].subtype for r in unclear)

    # supply weight: each distinct message counts once (its strongest member)
    W = 0.0
    supply_groups = 0
    for g in dd.groups:
        w = max((cls[i].weight for i in g), default=0.0)
        if w > 0:
            W += w
            supply_groups += 1
    channels = sorted({r.channel for r in supply})
    corroboration = min(1.0, max(0, len(channels) - 1) / 2)
    social = sum(r.channel == "social" for r in rs) / n_total
    bst = _burst(rs, p, normal_rate)
    issues, unlocated = _issues(supply, p.split_distance_m)

    volume = 1 - math.exp(-W / 3)
    viral = 1 - 0.4 * social if bst["burst"] else 1.0
    score = max(0.0, min(1.0, volume * (1 - 0.5 * echo) * (0.6 + 0.4 * corroboration) * viral))

    newest = max(parse_ts(r.ts) for r in rs)
    age_h = (now - newest).total_seconds() / 3600
    freshness = "live" if age_h <= p.fresh_hours else "stale"
    avg_map = sum(r.map_confidence for r in rs) / n_total
    conf = 0.8
    if supply_groups < 2:
        conf -= 0.2
    conf -= 0.3 * len(unclear) / n_total
    if avg_map < 0.8:
        conf -= 0.1
    if freshness == "stale":
        conf -= 0.15
    viral_flood = bst["burst"] and social >= 0.7      # a viral flood is weaker evidence than its size suggests
    if viral_flood:
        conf -= 0.1
    conf = round(max(0.2, min(0.9, conf)), 2)

    first, last = min(parse_ts(r.ts) for r in rs), newest
    span_min = round((last - first).total_seconds() / 60)
    ev: list[dict[str, Any]] = [
        {"code": "report_volume", "value": n_total,
         "text": f"{n_total} reports mapped to this DMA in the last {p.lookback_hours:g} h "
                 f"({first:%H:%M}-{last:%H:%M} UTC, {span_min} min)."},
        {"code": "report_dedup", "value": echo,
         "text": f"{n_unique} unique messages out of {n_total} (echo ratio {echo:.2f}): "
                 + ("many reports repeat the same message." if echo >= 0.3 else "little repetition.")},
    ]
    if supply:
        parts = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in sev.most_common())
        ev.append({"code": "report_issue", "value": len(issues),
                   "text": f"Suspected water-supply problem reported by {len(supply)} reports ({parts}); "
                           f"{len(issues)} separate issue(s) found. Needs field verification."})
    ev.append({"code": "report_channels", "value": len(channels),
               "text": f"Supply reports came through {len(channels)} channel(s): {', '.join(channels) or 'none'}; "
                       f"{social:.0%} of all reports are social media."})
    if bst["burst"]:
        ev.append({"code": "report_burst", "value": bst["max_in_window"],
                   "text": f"Burst: {bst['max_in_window']} reports within {p.window_minutes:g} min "
                           f"(about {bst['rate_vs_normal']:g}x this DMA's usual rate of {bst['normal_rate_per_hour']:.2f} reports/hour, "
                           f"{'from the generated report history' if bst['rate_source'] == 'history' else 'default value'}). "
                           "A burst alone is not proof of a physical loss."})
    if unclear:
        why = ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in unclear_why.most_common())
        ev.append({"code": "report_unclear", "value": len(unclear),
                   "text": f"{len(unclear)} report(s) are unclear ({why}) and are not counted as supply evidence."})
    has_coords = any(i["precision"].startswith("coordinates") for i in issues)
    unknown_loc = len(unlocated) + sum(i.get("assumed_same_place", 0) for i in issues)
    if supply and (not has_coords or unknown_loc):
        if not has_coords:
            txt = ("Location is only known to DMA level, so the number of separate leaks is unknown; "
                   "a survey of the whole DMA is the safe next step.")
        else:
            txt = (f"{unknown_loc} of {len(supply)} supply reports have no coordinates and were assumed to be at the "
                   "same place as the located reports, so the number of separate leaks may be higher than shown.")
        ev.append({"code": "report_location", "value": unknown_loc or len(supply), "text": txt})
    if dd.cross_dma:
        ev.append({"code": "report_review", "value": len(dd.cross_dma),
                   "text": f"{len(dd.cross_dma)} duplicate_of link(s) point to another DMA or an unmapped report; "
                           "not merged, needs review."})
    review = [r.report_id for r in rs if r.needs_review]
    if review:
        ev.append({"code": "report_review", "value": len(review),
                   "text": f"{len(review)} report(s) need review (location or mapping uncertain): {', '.join(review)}."})

    if before_repair:
        ev.append({"code": "report_predates_repair", "value": before_repair,
                   "text": f"{before_repair} earlier report(s) were sent before the repair closed at {repaired_at} "
                           "and are not counted."})
    return {"dma_id": dma_id, "role": ROLE, "version": VERSION, "as_of": as_of, "score": round(score, 3),
            "evidence": ev, "freshness": freshness, "confidence": conf,
            "details": {"total_reports": n_total, "span_minutes": span_min, "reports_before_repair": before_repair, "unique_messages": n_unique, "echo_ratio": echo,
                        "supply_reports": len(supply), "supply_issues": len(issues), "issues": issues,
                        "severity": dict(sev), "unclear_reports": len(unclear), "unclear_reasons": dict(unclear_why),
                        "channels": channels, "social_share": round(social, 3), "burst": bst,
                        "message_groups": dd.groups, "links": [vars(l) for l in dd.links],
                        "cross_dma_duplicate_of": dd.cross_dma, "duplicate_of_missing_target": dd.missing_target,
                        "unlocated_supply_reports": [r.report_id for r in unlocated],
                        "review_reports": review, "newest_report_age_hours": round(age_h, 2),
                        "components": {"volume": round(volume, 3), "echo_factor": round(1 - 0.5 * echo, 3),
                                       "corroboration": round(corroboration, 3), "viral_factor": round(viral, 3),
                                       "supply_weight": round(W, 2), "viral_flood": viral_flood},
                        "params": vars(p), "lexicon_status": LEXICON_STATUS, "classifier": cls_status}}


def run(conn: sqlite3.Connection, as_of: str | None = None, p: Params = PARAMS) -> list[dict[str, Any]]:
    """Role 3 output for every DMA, highest score first (same contract as Role 1 / Role 2)."""
    from app.ingest.scenarios import get_as_of
    as_of = as_of or get_as_of(conn)
    if not as_of:                                       # no data clock: nothing can be called 'current'
        return [_empty(r[0], "", "No data clock: reports were not assessed.")
                for r in conn.execute("SELECT dma_id FROM dma_master ORDER BY dma_id")]
    gaz = Gazetteer.from_connection(conn)
    cleaned = [r for r in clean_reports(load_reports(conn), gaz) if _ts_ok(r.ts)]   # unreadable times are skipped
    by_id = {r.report_id: r for r in cleaned}
    dmas = [r[0] for r in conn.execute("SELECT dma_id FROM dma_master ORDER BY dma_id")]
    repaired = {r[0]: r[1] for r in conn.execute(
        "SELECT dma_id, MAX(closed_at) FROM work_orders WHERE status = 'closed' AND closed_at IS NOT NULL "
        "AND closed_at <= ? AND resolution_code LIKE '%repaired' GROUP BY dma_id", (as_of,))}
    rates = _normal_rates(conn, p)
    out = [assess_dma(d, cleaned, by_id, gaz, as_of, p, repaired.get(d), rates.get(d)) for d in dmas]
    return sorted(out, key=lambda o: (-o["score"], o["dma_id"]))


def unassigned(conn: sqlite3.Connection, as_of: str | None = None) -> list[dict[str, Any]]:
    """Reports that could not be mapped to a DMA (never dropped; shown for review)."""
    from app.ingest.scenarios import get_as_of
    as_of = as_of or get_as_of(conn)
    gaz = Gazetteer.from_connection(conn)
    return [{"report_id": r.report_id, "ts": r.ts, "text": r.text_raw, "reason": r.review_reason}
            for r in clean_reports(load_reports(conn), gaz) if r.dma_id is None and _ts_ok(r.ts) and as_of and r.ts <= as_of]

def resolved_reports(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Per-report DMA resolution for the API / UI.

    Replaces the old `resolved_dma_id` and `review_flag` columns: ambiguous or unknown places come back with
    resolved_dma_id None and review_flag 1 (never guessed).
    """
    gaz = Gazetteer.from_connection(conn)
    rows = load_reports(conn)
    out = []
    for row, c in zip(rows, clean_reports(rows, gaz)):
        out.append({"report_id": row["report_id"], "ts": row["ts"], "channel": row["channel"], "text": row["text"],
                    "language": c.lang_detected, "language_label": row["language"], "landmark": row["landmark"],
                    "dma_id_hint": row["dma_id_hint"], "lat": row["lat"], "lon": row["lon"],
                    "duplicate_of": row["duplicate_of"], "resolved_dma_id": c.dma_id, "map_method": c.map_method,
                    "map_confidence": c.map_confidence,
                    "review_flag": int(c.needs_review or not _ts_ok(row["ts"])),
                    "review_reason": c.review_reason or (None if _ts_ok(row["ts"]) else "unparseable_time")})
    return out
