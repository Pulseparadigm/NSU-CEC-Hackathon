"""Scenario replay A-E on top of the loaded baseline, plus the "as-of" data clock.

The Data_Pack is from Dec 2025, so staleness is judged against a data clock (`as_of` in
app_state), not the wall clock. Loading the baseline sets it; each replay moves it forward
to the scenario time (never backwards, so B and C can be replayed together on one baseline).

  A  billing spike       JTR-002 2 Dec overlay (billed up, inflow flat)            -> as_of 2025-12-02T00:00Z
  B  report flood        10 DHN-003 reports + flat metric check at 18:00Z          -> as_of 2025-12-01T18:00Z
  C  stale pressure      sensor feed status + flag-only overlay (carry values fwd) -> as_of 2025-12-01T18:00Z
  D  combined stress     MDP-007 2 Dec leak + 3 Dec heat surge                     -> as_of 2025-12-03T00:00Z
  E  case closure        WO-8831 closed (merged by wo_id) + GUL-014 2 Dec normal   -> as_of 2025-12-02T00:00Z

Contract function for the API: replay_scenario(conn, data_dir, scenario_id) -> list[IngestReport].
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from app.cases.audit import write_audit
from app.contracts import IngestReport, case_outcome_from_work_order
from app.db import advance_as_of, bump_data_version
from app.db import get_as_of as _shared_get_as_of

from . import paths
from .db import get_state, set_state
from .loader import ingest_csv, log_reject
from .validate import format_ts, load_schema, parse_ts, validate_row

SCENARIOS: dict[str, dict[str, Any]] = {
    "A": {"folder": "scenario_a_billing_spike", "title": "Billing spike (artifact vs physical loss)"},
    "B": {"folder": "scenario_b_report_flood", "title": "Citizen report flood, flat metrics"},
    "C": {"folder": "scenario_c_stale_pressure", "title": "Stale / offline pressure feed"},
    "D": {"folder": "scenario_d_combined_stress", "title": "Leak + heat demand surge together"},
    "E": {"folder": "scenario_e_case_closure", "title": "Work order closed, metrics back to normal"},
}
OVERLAY_SOURCE = "overlay_flags"


# ---------------------------------------------------------------- data clock
def get_as_of(conn: sqlite3.Connection) -> str | None:
    return _shared_get_as_of(conn)


def advance_clock(conn: sqlite3.Connection, ts: str | None) -> str | None:
    """Move the data clock forward to ts (never backwards). Returns the clock after the move."""
    out = advance_as_of(conn, format_ts(parse_ts(ts)) if ts else None)
    conn.commit()
    return out


def baseline_clock(conn: sqlite3.Connection) -> str:
    """Latest event time in the baseline (2025-12-01T16:14Z for the Data_Pack)."""
    candidates = [
        conn.execute("SELECT MAX(ts) FROM dma_metrics").fetchone()[0],
        conn.execute("SELECT MAX(ts) FROM reports").fetchone()[0],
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


def _rejected_doc(conn, kind: str, source: str, doc: Any, reasons: list[str]) -> IngestReport:
    rep = IngestReport(kind=kind, source=source, rejected=1)
    rep.rejects.append(log_reject(conn, kind, source, None, doc, reasons))
    conn.commit()
    return rep


# ---------------------------------------------------------------- scenario C
def apply_feed_status(conn: sqlite3.Connection, doc: dict, source: str) -> IngestReport:
    """Scenario C: record sensor feed status; for each flag-only overlay row, carry the DMA's last
    known metric values forward with the new flags, keeping the original observation time."""
    errors = _schema_errors("pressure_feed_status", doc)
    if errors:
        return _rejected_doc(conn, "pressure_feed_status", source, doc, errors)

    rep = IngestReport(kind="pressure_feed_status", source=source)
    dmas = {r[0] for r in conn.execute("SELECT dma_id FROM dma_master")}
    times = [format_ts(parse_ts(o["ts"])) for o in doc["dma_metric_overlay"]]
    times += [format_ts(parse_ts(s["last_live_at"])) for s in doc["sensors"]]
    as_of = max(times, key=parse_ts)

    for s in doc["sensors"]:
        conn.execute(
            "INSERT INTO sensor_status (sensor_id, dma_id, feed_status, last_live_at, updated_as_of) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(sensor_id) DO UPDATE SET dma_id=excluded.dma_id, feed_status=excluded.feed_status,"
            " last_live_at=excluded.last_live_at, updated_as_of=excluded.updated_as_of",
            (s["sensor_id"], s["dma_id"], s["feed_status"], format_ts(parse_ts(s["last_live_at"])), as_of),
        )
        conn.execute("UPDATE pressure_events SET feed_status = ? WHERE sensor_id = ?", (s["feed_status"], s["sensor_id"]))
        rep.accepted += 1
        rep.notes.append(f"sensor {s['sensor_id']} ({s['dma_id']}): {s['feed_status']}, last live {s['last_live_at']}")

    for i, o in enumerate(doc["dma_metric_overlay"], start=1):
        ts = format_ts(parse_ts(o["ts"]))
        flags = list(dict.fromkeys(o["data_quality_flags"]))
        if "stale" not in flags:
            flags.insert(0, "stale")
        last = conn.execute(
            "SELECT * FROM dma_metrics WHERE dma_id = ? AND ts <= ? AND source != ? ORDER BY ts DESC, id DESC LIMIT 1",
            (o["dma_id"], ts, OVERLAY_SOURCE),
        ).fetchone()
        reasons = []
        if o["dma_id"] not in dmas:
            reasons.append(f"dma_id: unknown DMA {o['dma_id']!r} (not in dma_master)")
        elif last is None:
            reasons.append("no earlier metric row to carry forward")
        elif conn.execute("SELECT 1 FROM dma_metrics WHERE dma_id = ? AND ts = ?", (o["dma_id"], ts)).fetchone():
            reasons.append(f"duplicate dma_id+ts {o['dma_id']}/{ts} already loaded")
        if reasons:
            rep.rejected += 1
            rep.rejects.append(log_reject(conn, "dma_metrics", source, i, o, reasons))
            continue
        observed = last["observed_at"] or last["ts"]
        conn.execute(
            "INSERT INTO dma_metrics (dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl,"
            " data_quality_flags, source, observed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (o["dma_id"], ts, last["metered_consumption_kl"], last["night_flow_kl_h"], last["inflow_kl"],
             "|".join(flags), OVERLAY_SOURCE, observed),
        )
        rep.accepted += 1
        rep.notes.append(f"{o['dma_id']}: last values carried forward to {ts} as {'|'.join(flags)}, observed {observed}")
    set_state(conn, "global_ingest_status", doc["global_ingest_status"])
    advance_as_of(conn, as_of)
    bump_data_version(conn)
    conn.commit()
    return rep


# ---------------------------------------------------------------- scenario E
def merge_work_order_update(conn: sqlite3.Connection, update: dict, source: str) -> IngestReport:
    """Scenario E: merge a partial update into the work order with the same wo_id.
    Fields not in the update (assignee_role = owner, dma_id, ...) are kept. The change is audited,
    and open cases linked to the work order follow its closure."""
    clean, reasons = validate_row("work_order_update", update)
    existing = None
    if clean is not None:
        existing = conn.execute("SELECT * FROM work_orders WHERE wo_id = ?", (clean["wo_id"],)).fetchone()
        if existing is None:
            reasons = [f"wo_id: unknown work order {clean['wo_id']!r}"]
    if reasons:
        return _rejected_doc(conn, "work_order_update", source, update, reasons)

    changes = {f: v for f, v in clean.items() if f != "wo_id" and existing[f] != v}
    for field, new in changes.items():
        conn.execute(f"UPDATE work_orders SET {field} = ? WHERE wo_id = ?", (new, clean["wo_id"]))
    changed_at = clean.get("closed_at") or get_as_of(conn)
    if changed_at:
        advance_as_of(conn, changed_at)
    write_audit(conn, actor=f"system:{source}", entity_type="work_order", entity_id=clean["wo_id"],
                action="merge_update", from_status=existing["status"], to_status=clean["status"],
                details={**changes, "previous": {f: existing[f] for f in changes},
                         "owner_preserved": existing["assignee_role"]})
    rep = IngestReport(kind="work_order_update", source=source, accepted=1,
                       notes=[f"{clean['wo_id']}: " + ", ".join(f"{f} -> {v}" for f, v in changes.items())
                              + f"; owner {existing['assignee_role']} kept"])
    if clean["status"] == "closed":
        for c in conn.execute("SELECT * FROM cases WHERE linked_wo_id = ? AND status != 'closed'", (clean["wo_id"],)).fetchall():
            conn.execute("UPDATE cases SET status = 'closed', resolution_code = ?, updated_at = ? WHERE case_id = ?",
                         (case_outcome_from_work_order(clean.get("resolution_code")), clean.get("closed_at") or c["updated_at"], c["case_id"]))
            write_audit(conn, actor=f"system:{source}", entity_type="case", entity_id=c["case_id"], action="close",
                        from_status=c["status"], to_status="closed",
                        details={"reason": f"linked {clean['wo_id']} closed", **changes})
            rep.notes.append(f"case {c['case_id']} closed (linked {clean['wo_id']})")
    bump_data_version(conn)
    conn.commit()
    return rep


# ---------------------------------------------------------------- replay
def replay(conn: sqlite3.Connection, sid: str, force: bool = False) -> list[IngestReport]:
    """Apply scenario `sid` (A-E). A scenario already applied is skipped unless force=True."""
    sid = sid.upper()
    if sid not in SCENARIOS:
        raise ValueError(f"unknown scenario {sid!r}; expected one of {sorted(SCENARIOS)}")
    source = f"scenario_{sid}"
    state_key = f"scenario_{sid}_applied"
    if get_state(conn, state_key) and not force:
        return [IngestReport(kind=source, source=source, notes=[f"scenario {sid} already applied; skipped"])]

    folder = _folder(sid)
    out: list[IngestReport] = []
    if sid in ("A", "D"):
        out.append(ingest_csv(conn, folder / "dma_metrics_overlay.csv", "dma_metrics", source))
    elif sid == "B":
        out.append(ingest_csv(conn, folder / "citizen_reports_burst.csv", "citizen_reports", source))
        out.append(ingest_csv(conn, folder / "dma_metrics_overlay.csv", "dma_metrics", source))
    elif sid == "C":
        out.append(apply_feed_status(conn, _read_json(folder / "pressure_feed_status.json"), source))
    elif sid == "E":
        out.append(merge_work_order_update(conn, _read_json(folder / "work_order_update.json"), source))
        out.append(ingest_csv(conn, folder / "dma_metrics_normalize.csv", "dma_metrics", source))

    write_audit(conn, actor="system:replay", entity_type="scenario", entity_id=sid, action="replay",
                details={"files": SCENARIOS[sid]["folder"], "accepted": sum(r.accepted for r in out),
                         "rejected": sum(r.rejected for r in out), "as_of": get_as_of(conn)})
    set_state(conn, state_key, get_as_of(conn))
    set_state(conn, "last_scenario", sid)
    bump_data_version(conn)
    conn.commit()
    return out


def replay_scenario(conn: sqlite3.Connection, data_dir: str | Path | None, scenario_id: str) -> list[IngestReport]:
    """Contract function for the API."""
    if data_dir is not None:
        paths.use_data_dir(data_dir)
    return replay(conn, scenario_id)
