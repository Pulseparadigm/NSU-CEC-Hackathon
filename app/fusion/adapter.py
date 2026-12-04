"""Bridge between the fusion policy and the API (Member B).

The API (Member C) calls  build_queue(conn, as_of, disabled_roles)  on ITS database layout
(tables `reports`, `landmarks`, `app_state`, ...). The intelligence roles (Member A and B) read the ingest
layout (`citizen_reports`, `landmark_gazetteer`, `data_clock`, ...). This module:

  1. canonical(conn)  - returns a connection in the ingest layout: the same connection when it already has
                        that layout, otherwise a read-only in-memory COPY made from the API's tables
                        (nothing is written to the API's database; ground_truth_tag is never copied)
  2. build_queue(...) - runs the fusion policy on it and converts every DMA into a `QueueItem` dict
                        (field names of app/contracts.py on the API branch)

Wording rules: safe wording only; text comes from stored numbers. Never reads ground truth.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable

from . import policy

# Same labels as app/contracts.py (API branch). Used only when that module is not importable.
_PATTERN_LABELS = {
    "suspected_physical_loss": "Suspected physical loss - needs verification",
    "billing_artifact": "Likely billing/data artifact - not a leak signal",
    "report_cluster_unverified": "Report cluster - metrics flat, verify first",
    "demand_surge": "Demand surge - unusual pattern, not a leak signal",
    "multi_cause": "Multiple causes - suspected loss plus demand surge",
    "pressure_stress": "Pressure stress - unusual pattern",
    "normal": "No unusual pattern",
    "insufficient_data": "Insufficient data - needs review",
}
PATTERN_MAP = {
    "suspected_physical_loss": "suspected_physical_loss",
    "suspected_loss_with_demand_surge": "multi_cause",
    "billing_artifact": "billing_artifact",
    "demand_surge": "demand_surge",
    "report_driven_suspicion": "report_cluster_unverified",
    "resolved": "normal", "normal": "normal", "watch": "normal",
    "unknown": "insufficient_data",
}
FRESHNESS_MAP = {"live": "live", "stale": "stale", "offline": "offline", "unknown": "unknown", "none": "unknown"}
ROLE_NAMES = policy.ROLE_NAMES


def pattern_labels() -> dict[str, str]:
    try:
        from app.contracts import PATTERN_LABELS      # type: ignore
        return dict(PATTERN_LABELS)
    except Exception:
        return _PATTERN_LABELS


# ------------------------------------------------------------------ schema bridge
def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}


def _cols(conn: sqlite3.Connection, table: str) -> list[sqlite3.Row]:
    return list(conn.execute(f"PRAGMA table_info({table})"))


def _copy_table(src: sqlite3.Connection, dst: sqlite3.Connection, s_name: str, d_name: str,
                rename: dict[str, str] | None = None, skip: Iterable[str] = ()) -> int:
    """Copy rows between two layouts: columns present in both (optionally renamed); fill NOT NULL extras."""
    rename = rename or {}
    s_cols = {c["name"] for c in _cols(src, s_name)}
    d_info = _cols(dst, d_name)
    names, exprs, consts = [], [], {}
    for c in d_info:
        n = c["name"]
        if n in skip:
            continue
        s_n = rename.get(n, n)
        if s_n in s_cols:
            names.append(n)
            exprs.append(s_n)
        elif c["notnull"] and c["dflt_value"] is None and not c["pk"]:
            consts[n] = {"source": "app_db_copy", "ingested_at": "1970-01-01T00:00:00Z"}.get(n, "")
    rows = src.execute(f"SELECT {', '.join(exprs)} FROM {s_name}").fetchall()
    all_names = names + list(consts)
    dst.executemany(f"INSERT OR IGNORE INTO {d_name} ({', '.join(all_names)}) VALUES ({', '.join('?' * len(all_names))})",
                    [tuple(r) + tuple(consts.values()) for r in rows])
    return len(rows)


def _geometry(raw: str) -> str | None:
    try:
        g = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if g.get("type") == "Feature":
        g = g.get("geometry")
    return json.dumps(g) if g and g.get("type") in ("Polygon", "MultiPolygon") else None


def _state(src: sqlite3.Connection, key: str) -> str | None:
    r = src.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
    return r[0] if r and r[0] is not None else None


def _baseline_clock(src: sqlite3.Connection) -> str | None:
    """Latest time among ORIGINAL rows (the baseline); scenario rows must not move it."""
    cands = []
    for sql in ("SELECT MAX(ts) FROM dma_metrics WHERE source = 'original'",
                "SELECT MAX(ts) FROM reports WHERE source = 'original'",
                "SELECT MAX(ts_start) FROM pressure_events", "SELECT MAX(opened_at) FROM work_orders"):
        try:
            v = src.execute(sql).fetchone()[0]
        except sqlite3.Error:
            v = None
        if v:
            cands.append(v)
    return max(cands) if cands else None


def canonical(conn: sqlite3.Connection, as_of: str | None = None) -> tuple[sqlite3.Connection, bool]:
    """(connection in ingest layout, is_copy)."""
    t = _tables(conn)
    if {"citizen_reports", "data_clock"} <= t:
        return conn, False
    if {"citizen_reports", "app_state"} <= t:
        # One shared layout (Member A's app.ingest writes the API tables and adds its views):
        # the roles read this database directly, nothing to copy.
        return conn, False
    if not {"reports", "app_state", "dma_master"} <= t:
        raise ValueError("unknown database layout: expected ingest tables or API tables")
    from app.ingest.db import connect as ingest_connect, set_state
    dst = ingest_connect(":memory:")
    # The ingest layout is now the API layout (+ Member A's views), so tables copy under the same names.
    pairs = [(n, n) for n in ("dma_master", "dma_metrics", "reports", "work_orders", "pressure_events",
                              "critical_sites", "crews", "landmarks")]
    for s, d in pairs:
        if s in t:
            _copy_table(conn, dst, s, d, skip=("ground_truth_tag",))
    if "sensor_status" in t:
        _copy_table(conn, dst, "sensor_status", "sensor_status", rename={"as_of": "updated_as_of"})
    if "dma_boundaries" in t:
        for r in conn.execute("SELECT dma_id, geojson FROM dma_boundaries"):
            g = _geometry(r["geojson"])
            if g:
                dst.execute("INSERT OR REPLACE INTO dma_boundaries (dma_id, geojson) VALUES (?, ?)", (r["dma_id"], g))
    clock = as_of or _state(conn, "as_of") or _baseline_clock(conn)
    if clock:
        set_state(dst, "as_of", clock)
    set_state(dst, "global_ingest_status", _state(conn, "global_ingest_status") or "ok")
    base = _state(conn, "baseline_as_of") or _baseline_clock(conn) or clock
    if base:
        set_state(dst, "baseline_as_of", base)
    dst.commit()
    return dst, True


# ------------------------------------------------------------------ conversion to QueueItem
def _band(conf: float) -> str:
    return "high" if conf >= 0.75 else "medium" if conf >= 0.5 else "low"


def _evidence(e: dict[str, Any]) -> dict[str, Any]:
    return {"label": e["code"].replace("_", " ").capitalize(), "value": e.get("value"), "unit": None,
            "source": e.get("role"), "note": e["text"]}


def _factors(i: dict[str, Any]) -> list[dict[str, Any]]:
    """priority = evidence * (a + b*impact): additive role parts use the base share a, impact adds the rest."""
    a, b = i["factor_parts"]["consequence_mix"]
    weights, scores = i["factor_parts"]["evidence_weights"], i["factor_parts"]["role_scores"]
    out, total = [], 0.0
    for n in ("temporal", "hydraulic", "reports"):
        if n in weights:
            contrib = weights[n] * scores[n] * a
            total += contrib
            out.append({"name": f"{n} role", "contribution": round(contrib, 4), "weight": round(weights[n], 3),
                        "raw": scores[n], "detail": f"{n} score {scores[n]:.2f} x weight {weights[n]:.2f}"})
    impact_part = i["evidence_score"] * b * i["consequence"]
    total += impact_part
    out.append({"name": "impact (consequence if real)", "contribution": round(impact_part, 4), "weight": b,
                "raw": i["consequence"], "detail": f"critical sites, population, loss size, urgency (score {i['consequence']:.2f})"})
    gap = round(i["priority"] - total, 4)
    if abs(gap) >= 0.0005:
        rule = ", ".join(r for r in i["rules_fired"]) or "policy"
        out.append({"name": "policy adjustment", "contribution": gap, "weight": 1.0, "raw": None,
                    "detail": f"set by rule(s): {rule}"})
    return out


def _role_outputs(i: dict[str, Any], evidence: list[dict[str, Any]], failed: set[str]) -> list[dict[str, Any]]:
    outs = []
    for n in ROLE_NAMES:
        r = i["roles"].get(n)
        if not r:
            outs.append({"dma_id": i["dma_id"], "role": n, "score": 0.0, "evidence": [], "freshness": "unknown",
                         "confidence": 0.0, "as_of": i["as_of"], "pattern": None, "status": "down"})
            continue
        status = "no_data" if r["freshness"] == "none" else "ok"
        outs.append({"dma_id": i["dma_id"], "role": n, "score": r["score"], "evidence": [e for e in evidence if e["source"] == n],
                     "freshness": FRESHNESS_MAP.get(r["freshness"], "unknown"), "confidence": r["confidence"],
                     "as_of": i["as_of"], "pattern": r.get("pattern"), "status": status})
    return outs


def _explanation(i: dict[str, Any]) -> str:
    parts = list(i["narrative"])
    job = i["next_step"]["text"]
    if job:
        parts.append(f"Suggested next step: {job}.")
    parts.append(f"Priority {i['priority']:.2f}, confidence {i['confidence']:.2f}"
                 + (" - human review required." if i["review_required"] else "."))
    return " ".join(parts)


def to_queue_item(i: dict[str, Any], schedule: dict[str, Any], rank: int, labels: dict[str, str]) -> dict[str, Any]:
    pattern = PATTERN_MAP.get(i["pattern"], "insufficient_data")
    evidence = [_evidence(e) for e in i["evidence"]]
    assigned = next((a for a in schedule["assigned"] if a["dma_id"] == i["dma_id"]), None)
    waiting = next((w for w in schedule["waiting"] if w["dma_id"] == i["dma_id"]), None)
    caveats = list(i["caveats"])
    if waiting:
        caveats.append(f"Suggested {waiting['job'].replace('_', ' ')} is waiting: {waiting['reason']}.")
    hyd = i["roles"].get("hydraulic")
    job_text = i["next_step"]["text"]
    if job_text:
        next_step = f"{job_text}. A person decides and dispatches."
    elif i["pattern"] == "resolved":
        next_step = "Case closed after repair; keep watching the next readings."
    elif i["pattern"] == "normal":
        next_step = "No action needed; keep monitoring."
    else:
        next_step = "Needs verification by a human."
    return {
        "rank": rank, "dma_id": i["dma_id"], "dma_name": i.get("name") or "", "priority_score": i["priority"],
        "pattern": pattern, "pattern_label": labels.get(pattern, pattern), "confidence": i["confidence"],
        "confidence_band": _band(i["confidence"]), "review_required": i["review_required"],
        "freshness": FRESHNESS_MAP.get((hyd or {}).get("freshness", "unknown"), "unknown"),
        "rank_frozen_at": i["rank_frozen_at"], "factors": _factors(i), "evidence": evidence,
        "role_outputs": _role_outputs(i, evidence, set()), "next_step": next_step,
        "recommended_crew": (f"{assigned['crew_id']} (suggested; needs human confirmation)" if assigned else None),
        "caveats": caveats,
        "alternatives": [f"{a['option']} - {a['status']}: {a['why']}" for a in i["alternatives"]],
        "human_decisions": [h[0].upper() + h[1:] for h in i["human_decides"]],
        "explanation_en": _explanation(i), "alert_bn": None,
    }


# ------------------------------------------------------------------ the function the API calls
def build_queue(conn: sqlite3.Connection, as_of: str | None = None,
                disabled_roles: Iterable[str] = ()) -> list[dict[str, Any]]:
    """Every DMA, ranked 1..n, as QueueItem dicts. Raises on real errors (the API then uses its fallback)."""
    ca, is_copy = canonical(conn, as_of)
    try:
        res = policy.run(ca, as_of=as_of or None, disabled_roles=tuple(disabled_roles))
    finally:
        if is_copy:
            ca.close()
    labels = pattern_labels()
    live, closed = res["queue"], res["closed"]
    items = [to_queue_item(i, res["schedule"], i["rank"], labels) for i in live]
    items += [to_queue_item(i, res["schedule"], len(live) + n, labels) for n, i in enumerate(closed, 1)]
    return items
