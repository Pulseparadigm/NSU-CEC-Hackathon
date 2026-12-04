"""Scenario replay A-E on top of the loaded baseline, plus the "as-of" data clock.

The Data_Pack is from Dec 2025, so staleness is judged against a data clock (`as_of`),
not the wall clock. Loading the baseline sets it; each replay moves it forward to the
scenario time (never backwards, so B and C can be replayed together on one baseline).

  A  billing spike       JTR-002 2 Dec overlay (billed up, inflow flat)            -> as_of 2025-12-02T00:00Z
  B  report flood        10 DHN-003 reports + flat metric check at 18:00Z          -> as_of 2025-12-01T18:00Z
  C  stale pressure      sensor feed status + flag-only overlay (carry values fwd) -> as_of 2025-12-01T18:00Z
  D  combined stress     MDP-007 2 Dec leak + 3 Dec heat surge                     -> as_of 2025-12-03T00:00Z
  E  case closure        WO-8831 closed (merged by wo_id) + GUL-014 2 Dec normal   -> as_of 2025-12-02T00:00Z
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from . import paths
from .db import get_state, set_state
from .loader import IngestResult, ingest_csv, now_utc
from .validate import format_ts, load_schema, parse_ts, validate_row

SCENARIOS: dict[str, dict[str, Any]] = {
    "A": {"folder": "scenario_a_billing_spike", "title": "Billing spike (artifact vs physical loss)"},
    "B": {"folder": "scenario_b_report_flood", "title": "Citizen report flood, flat metrics"},
    "C": {"folder": "scenario_c_stale_pressure", "title": "Stale / offline pressure feed"},
    "D": {"folder": "scenario_d_combined_stress", "title": "Leak + heat demand surge together"},
    "E": {"folder": "scenario_e_case_closure", "title": "Work order closed, metrics back to normal"},
}


# ---------------------------------------------------------------- data clock
def get_as_of(conn: sqlite3.Connection) -> str | None:
    return get_state(conn, "as_of")


def advance_clock(conn: sqlite3.Connection, ts: str) -> str:
    """Move the data clock forward to ts (never backwards). Returns the clock after the move."""
    current = get_as_of(conn)
    if current is None or parse_ts(ts) > parse_ts(current):
        set_state(conn, "as_of", ts)
        return ts
    return current


def baseline_clock(conn: sqlite3.Connection) -> str:
    """Latest event time in the baseline (2025-12-01T16:14Z for the Data_Pack)."""
    candidates = [
        conn.execute("SELECT MAX(ts) FROM dma_metrics").fetchone()[0],
        conn.execute("SELECT MAX(ts) FROM citizen_reports").fetchone()[0],
        conn.execute("SELECT MAX(ts_start) FROM pressure_events").fetchone()[0],
        conn.execute("SELECT MAX(opened_at) FROM work_orders").fetchone()[0],
    ]
    return max((c for c in candidates if c), key=parse_ts)


# ---------------------------------------------------------------- helpers
def _folder(sid: str) -> Path:
    return paths.scenarios_dir() / SCENARIOS[sid]["folder"]


def _read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _schema_errors(kind: str, doc: Any) -> list[str]:
    errs = Draft202012Validator(load_schema(kind)).iter_errors(doc)
    return [f"{'.'.join(map(str, e.path)) or 'document'}: {e.message}" for e in errs]


def _reject_doc(conn, kind: str, source_file: str, doc: Any, reasons: list[str]) -> IngestResult:
    ts = now_utc()
    conn.execute(
        "INSERT INTO ingest_rejects (kind, source_file, row_number, raw_json, reasons_json, rejected_at)"
        " VALUES (?, ?, NULL, ?, ?, ?)",
        (kind, source_file, json.dumps(doc, ensure_ascii=False), json.dumps(reasons, ensure_ascii=False), ts),
    )
    conn.execute(
        "INSERT INTO ingest_log (kind, source_file, source, accepted, rejected, ingested_at) VALUES (?, ?, 'scenario', 0, 1, ?)",
        (kind, source_file, ts),
    )
    conn.commit()
    res = IngestResult(kind=kind, source_file=source_file, rejected=1)
    res.rejects.append({"row_number": None, "raw": doc, "reasons": reasons})
    return res


def _max_ts(*values: str | None) -> str:
    return max((v for v in values if v), key=parse_ts)


# ---------------------------------------------------------------- scenario C
def apply_feed_status(conn: sqlite3.Connection, doc: dict, source: str, source_file: str) -> dict[str, Any]:
    """Scenario C: record sensor feed status; for each flag-only overlay row, carry the DMA's last
    known metric values forward with the new flags, keeping the original observation time."""
    errors = _schema_errors("pressure_feed_status", doc)
    if errors:
        return {"rejected": _reject_doc(conn, "pressure_feed_status", source_file, doc, errors).as_dict()}

    dmas = {r[0] for r in conn.execute("SELECT dma_id FROM dma_master")}
    overlay_times = [format_ts(parse_ts(o["ts"])) for o in doc["dma_metric_overlay"]]
    as_of = _max_ts(*overlay_times, *[s["last_live_at"] for s in doc["sensors"]])
    as_of = format_ts(parse_ts(as_of))

    for s in doc["sensors"]:
        conn.execute(
            "INSERT INTO sensor_status (sensor_id, dma_id, feed_status, last_live_at, as_of, source) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(sensor_id) DO UPDATE SET dma_id=excluded.dma_id, feed_status=excluded.feed_status,"
            " last_live_at=excluded.last_live_at, as_of=excluded.as_of, source=excluded.source",
            (s["sensor_id"], s["dma_id"], s["feed_status"], format_ts(parse_ts(s["last_live_at"])), as_of, source),
        )

    carried, rejects = [], []
    now = now_utc()
    for i, o in enumerate(doc["dma_metric_overlay"], start=1):
        ts = format_ts(parse_ts(o["ts"]))
        flags = list(dict.fromkeys(o["data_quality_flags"]))
        if "stale" not in flags:
            flags.insert(0, "stale")
        last = conn.execute(
            "SELECT * FROM dma_metrics WHERE dma_id = ? AND ts <= ? ORDER BY ts DESC LIMIT 1", (o["dma_id"], ts)
        ).fetchone()
        reasons = []
        if o["dma_id"] not in dmas:
            reasons.append(f"dma_id: unknown DMA {o['dma_id']!r} (not in dma_master)")
        elif last is None:
            reasons.append("no earlier metric row to carry forward")
        elif last["ts"] == ts:
            reasons.append(f"duplicate dma_id+ts {o['dma_id']}/{ts} already loaded")
        if reasons:
            rejects.append({"row_number": i, "raw": o, "reasons": reasons})
            conn.execute(
                "INSERT INTO ingest_rejects (kind, source_file, row_number, raw_json, reasons_json, rejected_at) VALUES (?, ?, ?, ?, ?, ?)",
                ("dma_metrics", source_file, i, json.dumps(o, ensure_ascii=False), json.dumps(reasons), now),
            )
            continue
        conn.execute(
            "INSERT INTO dma_metrics (dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl,"
            " data_quality_flags, observed_at, source, source_file, ingested_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (o["dma_id"], ts, last["metered_consumption_kl"], last["night_flow_kl_h"], last["inflow_kl"],
             "|".join(flags), last["observed_at"] or last["ts"], source, source_file, now),
        )
        carried.append({"dma_id": o["dma_id"], "ts": ts, "flags": flags, "values_observed_at": last["observed_at"] or last["ts"]})
    conn.execute(
        "INSERT INTO ingest_log (kind, source_file, source, accepted, rejected, ingested_at) VALUES ('pressure_feed_status', ?, ?, ?, ?, ?)",
        (source_file, source, len(doc["sensors"]) + len(carried), len(rejects), now),
    )
    conn.commit()
    set_state(conn, "global_ingest_status", doc["global_ingest_status"])
    return {"sensors": len(doc["sensors"]), "carried_forward": carried, "rejects": rejects, "as_of": as_of,
            "global_ingest_status": doc["global_ingest_status"]}


# ---------------------------------------------------------------- scenario E
def merge_work_order_update(conn: sqlite3.Connection, update: dict, source: str, source_file: str) -> dict[str, Any]:
    """Scenario E: merge a partial update into the work order with the same wo_id.
    Fields not in the update (assignee_role, dma_id, ...) are kept. Each changed field is logged."""
    clean, reasons = validate_row("work_order_update", update)
    existing = None
    if clean is not None:
        existing = conn.execute("SELECT * FROM work_orders WHERE wo_id = ?", (clean["wo_id"],)).fetchone()
        if existing is None:
            reasons = [f"wo_id: unknown work order {clean['wo_id']!r}"]
    if reasons:
        return {"rejected": _reject_doc(conn, "work_order_update", source_file, update, reasons).as_dict()}

    changed_at = clean.get("closed_at") or get_as_of(conn) or now_utc()
    changes = []
    for field, new in clean.items():
        if field == "wo_id" or existing[field] == new:
            continue
        changes.append({"field": field, "old": existing[field], "new": new})
        conn.execute(f"UPDATE work_orders SET {field} = ? WHERE wo_id = ?", (new, clean["wo_id"]))
        conn.execute(
            "INSERT INTO wo_update_log (wo_id, field, old_value, new_value, source, changed_at) VALUES (?, ?, ?, ?, ?, ?)",
            (clean["wo_id"], field, None if existing[field] is None else str(existing[field]),
             None if new is None else str(new), source, changed_at),
        )
    conn.execute("UPDATE work_orders SET updated_at = ? WHERE wo_id = ?", (changed_at, clean["wo_id"]))
    conn.execute(
        "INSERT INTO ingest_log (kind, source_file, source, accepted, rejected, ingested_at) VALUES ('work_order_update', ?, ?, 1, 0, ?)",
        (source_file, source, now_utc()),
    )
    conn.commit()
    return {"wo_id": clean["wo_id"], "changes": changes, "assignee_role_kept": existing["assignee_role"],
            "changed_at": changed_at}


# ---------------------------------------------------------------- replay
def _csv_max_ts(res: IngestResult, conn, kind: str) -> str | None:
    col = "ts"
    return conn.execute(f"SELECT MAX({col}) FROM {kind} WHERE source_file = ?", (res.source_file,)).fetchone()[0]


def replay(conn: sqlite3.Connection, sid: str, force: bool = False) -> dict[str, Any]:
    """Apply scenario `sid` (A-E). A scenario already applied is skipped unless force=True."""
    sid = sid.upper()
    if sid not in SCENARIOS:
        raise ValueError(f"unknown scenario {sid!r}; expected one of {sorted(SCENARIOS)}")
    state_key = f"scenario_{sid}_applied"
    if get_state(conn, state_key) and not force:
        return {"scenario": sid, "skipped": "already applied", "as_of": get_as_of(conn)}

    folder, source = _folder(sid), f"scenario_{sid.lower()}"
    out: dict[str, Any] = {"scenario": sid, "title": SCENARIOS[sid]["title"], "steps": {}}
    times: list[str | None] = []

    def csv_step(name: str, kind: str) -> None:
        res = ingest_csv(conn, folder / name, kind, source=source)
        out["steps"][name] = {"accepted": res.accepted, "rejected": res.rejected, "rejects": res.rejects}
        times.append(_csv_max_ts(res, conn, kind))

    if sid == "A":
        csv_step("dma_metrics_overlay.csv", "dma_metrics")
    elif sid == "B":
        csv_step("citizen_reports_burst.csv", "citizen_reports")
        csv_step("dma_metrics_overlay.csv", "dma_metrics")
    elif sid == "C":
        rel = f"scenarios/{SCENARIOS['C']['folder']}/pressure_feed_status.json"
        res = apply_feed_status(conn, _read_json(folder / "pressure_feed_status.json"), source, rel)
        out["steps"]["pressure_feed_status.json"] = res
        times.append(res.get("as_of"))
    elif sid == "D":
        csv_step("dma_metrics_overlay.csv", "dma_metrics")
    elif sid == "E":
        rel = f"scenarios/{SCENARIOS['E']['folder']}/work_order_update.json"
        res = merge_work_order_update(conn, _read_json(folder / "work_order_update.json"), source, rel)
        out["steps"]["work_order_update.json"] = res
        times.append(res.get("changed_at"))
        csv_step("dma_metrics_normalize.csv", "dma_metrics")

    if any(times):
        out["as_of"] = advance_clock(conn, _max_ts(*times))
    else:
        out["as_of"] = get_as_of(conn)
    set_state(conn, state_key, now_utc())
    set_state(conn, "last_scenario", sid)
    return out
