"""Role 2 - Hydraulic / network stress (Member A).

Per DMA, at the data clock:
  - pressure events: open (no end, or end after the clock) count fully, events closed in the
    last 72 h count half; weighted by severity
  - sensor freshness: live / stale / offline from the feed-status table (scenario C) or the
    latest pressure event; `unknown` when the DMA has no pressure sensor in the data
  - open work orders: type, age (opened_at -> clock), SLA hours left (snapshot value
    minus the data time elapsed since the baseline load)
Entry points: assess_dma(...) -> rich dict with `details`; score(conn, dma_id, as_of) -> RoleOutput.

`illegal_connection_review` work orders are a review category only, never a finding.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from app.contracts import RoleOutput
from app.db import get_state
from app.ingest.validate import parse_ts
from app.roles.temporal import data_clock, to_role_output

ROLE = "hydraulic"
VERSION = "hydraulic_v1"
SEVERITY = {"low": 0.3, "medium": 0.6, "high": 1.0}
RECENT_HOURS = 72
WO_TYPE_WEIGHT = {"suspected_leak": 1.0, "pressure_survey": 0.6, "meter_audit": 0.3, "illegal_connection_review": 0.3}
WO_OPEN = ("open", "assigned", "in_progress", "escalated")
CONFIDENCE = {"live": 0.85, "stale": 0.5, "offline": 0.25, "unknown": 0.45}


def _hours(a: str, b: str) -> float:
    return (parse_ts(b) - parse_ts(a)).total_seconds() / 3600


def _sensor_freshness(conn, dma_id: str, as_of: str) -> dict[str, Any]:
    rows = conn.execute("SELECT * FROM sensor_status WHERE dma_id = ? AND (updated_as_of IS NULL OR updated_as_of <= ?)",
                        (dma_id, as_of)).fetchall()
    if rows:
        worst = max(rows, key=lambda r: ["live", "stale", "offline"].index(r["feed_status"]))
        return {"status": worst["feed_status"], "sensor_id": worst["sensor_id"], "last_live_at": worst["last_live_at"],
                "hours_since_live": round(_hours(worst["last_live_at"], as_of), 1) if worst["last_live_at"] else None,
                "source": "feed_status"}
    ev = conn.execute(
        "SELECT * FROM pressure_events WHERE dma_id = ? AND ts_start <= ? ORDER BY ts_start DESC LIMIT 1", (dma_id, as_of)
    ).fetchone()
    if ev and ev["feed_status"]:
        return {"status": ev["feed_status"], "sensor_id": ev["sensor_id"], "last_live_at": None,
                "hours_since_live": None, "source": "pressure_event"}
    return {"status": "unknown", "sensor_id": None, "last_live_at": None, "hours_since_live": None, "source": None}


def assess_dma(conn: sqlite3.Connection, dma_id: str, as_of: str | None = None) -> dict[str, Any]:
    as_of = as_of or data_clock(conn)
    baseline_as_of = get_state(conn, "baseline_as_of") or as_of
    ev: list[dict[str, Any]] = []

    # ---- sensor freshness
    sensor = _sensor_freshness(conn, dma_id, as_of)
    freshness = sensor["status"]
    if freshness in ("stale", "offline"):
        ev.append({"code": f"sensor_{freshness}", "value": sensor["hours_since_live"],
                   "text": f"Pressure sensor {sensor['sensor_id']} is {freshness}; last live reading "
                           f"{sensor['last_live_at']} ({sensor['hours_since_live']} h before the data clock). "
                           "Pressure evidence is not current."})
    elif freshness == "unknown":
        ev.append({"code": "no_pressure_sensor", "text": "No pressure sensor data for this DMA; hydraulic view uses work orders only."})

    # ---- work orders (also needed to discount events already addressed by a repair)
    wos = conn.execute("SELECT * FROM work_orders WHERE dma_id = ? AND opened_at <= ?", (dma_id, as_of)).fetchall()
    repaired_at = [w["closed_at"] for w in wos if w["status"] == "closed" and w["closed_at"] and w["closed_at"] <= as_of
                   and (w["resolution_code"] or "").endswith("repaired")]

    # ---- pressure events
    p_score, events, no_value = 0.0, [], []
    for e in conn.execute("SELECT * FROM pressure_events WHERE dma_id = ? AND ts_start <= ? ORDER BY ts_start", (dma_id, as_of)):
        if not isinstance(e["pressure_kpa"], (int, float)):  # no reading (NULL / text): skip, never score it
            no_value.append(e["event_id"])
            continue
        is_open = e["ts_end"] is None or e["ts_end"] > as_of
        hours_since_end = None if is_open else _hours(e["ts_end"], as_of)
        if not is_open and hours_since_end > RECENT_HOURS:
            continue
        weight = SEVERITY.get(e["severity"], 0.5) * (1.0 if is_open else 0.5)
        note = ""
        if is_open and any(r >= e["ts_start"] for r in repaired_at):
            weight *= 0.5
            note = " A repair was recorded after it started; waiting for the sensor to confirm recovery."
        p_score = max(p_score, weight)
        events.append({"event_id": e["event_id"], "severity": e["severity"], "pressure_kpa": e["pressure_kpa"],
                       "open": is_open, "ts_start": e["ts_start"], "ts_end": e["ts_end"]})
        state = f"open since {e['ts_start']}" if is_open else f"{e['ts_start']} to {e['ts_end']}"
        ev.append({"code": "pressure_event", "value": e["pressure_kpa"], "severity": e["severity"],
                   "text": f"Low-pressure event {e['event_id']} ({e['severity']}, {e['pressure_kpa']:g} kPa), {state}.{note}"})
    if no_value:
        ev.append({"code": "pressure_event_no_value", "value": len(no_value),
                   "text": f"{len(no_value)} pressure event(s) without a pressure value were skipped "
                           f"({', '.join(no_value)}); they are not scored."})

    # ---- open work orders
    elapsed_h = max(0.0, _hours(baseline_as_of, as_of))
    wo_score, sla_score, open_wos = 0.0, 0.0, []
    for w in wos:
        if w["status"] == "closed":
            if w["closed_at"] and w["closed_at"] <= as_of:
                ev.append({"code": "wo_closed", "text": f"{w['wo_id']} ({w['type']}) closed {w['closed_at']}"
                           + (f", resolution {w['resolution_code']}" if w["resolution_code"] else "") + "."})
            continue
        if w["status"] not in WO_OPEN:
            continue
        age_days = _hours(w["opened_at"], as_of) / 24
        sla_left = None if w["sla_hours_remaining"] is None else w["sla_hours_remaining"] - elapsed_h
        wo_score = max(wo_score, WO_TYPE_WEIGHT.get(w["type"], 0.3) * min(1.0, 0.4 + age_days / 14))
        if sla_left is not None:
            sla_score = max(sla_score, 1.0 if sla_left <= 24 else 0.8 if sla_left <= 48 else 0.5 if sla_left <= 72 else 0.2)
        owner = w["assignee_role"] or "unassigned"
        open_wos.append({"wo_id": w["wo_id"], "type": w["type"], "status": w["status"], "age_days": round(age_days, 1),
                         "sla_hours_left": None if sla_left is None else round(sla_left, 1), "owner": owner})
        label = "review category only, not a finding" if w["type"] == "illegal_connection_review" else w["type"]
        sla_txt = "" if sla_left is None else (f", SLA {sla_left:.0f} h left" if sla_left > 0 else f", SLA overdue by {-sla_left:.0f} h")
        ev.append({"code": "open_work_order", "value": round(age_days, 1),
                   "text": f"{w['wo_id']} ({label}) {w['status']} for {age_days:.1f} days{sla_txt}; owner {owner}."})

    score = 0.5 * p_score + 0.3 * wo_score + 0.2 * sla_score
    conf = CONFIDENCE[freshness]
    if not events and not open_wos:
        ev.append({"code": "no_hydraulic_signal", "text": "No open pressure events or work orders."})

    return {"dma_id": dma_id, "role": ROLE, "version": VERSION, "as_of": as_of, "score": round(score, 3),
            "evidence": ev, "freshness": freshness, "confidence": conf,
            "details": {"sensor": sensor, "pressure_events": events, "open_work_orders": open_wos,
                        "pressure_component": round(p_score, 3), "work_order_component": round(wo_score, 3),
                        "sla_component": round(sla_score, 3)}}


def run(conn: sqlite3.Connection, as_of: str | None = None) -> list[dict[str, Any]]:
    """Role 2 output for every DMA, highest score first."""
    as_of = as_of or data_clock(conn)
    dmas = [r[0] for r in conn.execute("SELECT dma_id FROM dma_master ORDER BY dma_id")]
    return sorted((assess_dma(conn, d, as_of) for d in dmas), key=lambda o: -o["score"])


def score(conn: sqlite3.Connection, dma_id: str, as_of: str | None = None) -> RoleOutput:
    """Contract entry point for fusion: Role 2 output for one DMA."""
    return to_role_output(assess_dma(conn, dma_id, as_of))
