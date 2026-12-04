"""Built-in ingest + scenario replay used until Member A's `app.ingest` lands.

Validates every row against Data_Pack/schemas (JSON Schema 2020-12), applies the documented CSV
quirks (pipe-separated flags, literal "null", empty -> missing), checks DMA ids against the master
list, and writes each rejected row with its reason to `ingest_rejects`. Original rows are never
changed; each metric row carries `source`.
"""
from __future__ import annotations

import csv
import json
import logging
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Optional

from jsonschema import Draft202012Validator

from app.api.timeutil import parse_ts
from app.cases.audit import write_audit
from app.contracts import IngestReport, RejectRow
from app.db import advance_as_of, bump_data_version, set_state

log = logging.getLogger("ingest")

# kind -> (schema file, baseline sample file)
KINDS: dict[str, tuple[str, Optional[str]]] = {
    "dma_master": ("dma_master.schema.json", "dma_master.csv"),
    "landmark_gazetteer": ("landmark_gazetteer.schema.json", "landmark_gazetteer.csv"),
    "crews": ("crews.schema.json", "crews.csv"),
    "critical_sites": ("critical_sites.schema.json", "critical_sites.csv"),
    "dma_metrics": ("dma_metrics.schema.json", "dma_metrics.csv"),
    "citizen_reports": ("citizen_reports.schema.json", "citizen_reports.csv"),
    "work_orders": ("work_orders.schema.json", "work_orders.csv"),
    "pressure_events": ("pressure_events.schema.json", "pressure_events.csv"),
}
BASELINE_ORDER = list(KINDS)  # dma_master first: everything else is checked against it
NEEDS_KNOWN_DMA = {"dma_metrics": "dma_id", "work_orders": "dma_id", "pressure_events": "dma_id",
                   "critical_sites": "dma_id", "landmark_gazetteer": "dma_id"}

_schema_cache: dict[tuple[str, str], dict] = {}


def load_schema(data_dir: Path, name: str) -> dict:
    key = (str(data_dir), name)
    if key not in _schema_cache:
        _schema_cache[key] = json.loads((data_dir / "schemas" / name).read_text(encoding="utf-8"))
    return _schema_cache[key]


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return [dict(r) for r in csv.DictReader(fh)]


def _types(spec: dict) -> list[str]:
    t = spec.get("type")
    return t if isinstance(t, list) else ([t] if t else [])


def coerce_row(raw: dict[str, Any], schema: dict) -> dict[str, Any]:
    """CSV strings -> typed values per schema. Values that cannot be coerced are left as-is
    so the schema validator reports them (e.g. 'abc' for a number)."""
    props = schema.get("properties", {})
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if key is None:
            continue
        spec = props.get(key, {})
        types = _types(spec)
        if isinstance(value, str):
            value = value.strip()
            if value == "":
                continue  # missing -> let "required" catch it
            if value.lower() == "null" and "null" in types:
                out[key] = None
                continue
            if "array" in types:
                out[key] = [v.strip() for v in value.split("|") if v.strip()]
                continue
            if "integer" in types:
                try:
                    out[key] = int(value)
                    continue
                except ValueError:
                    pass
            if "number" in types:
                try:
                    out[key] = float(value)
                    continue
                except ValueError:
                    pass
        out[key] = value
    return out


def validate_row(row: dict[str, Any], schema: dict, known_dmas: Optional[set[str]], dma_field: Optional[str]) -> list[str]:
    errors = []
    for err in Draft202012Validator(schema).iter_errors(row):
        where = ".".join(str(p) for p in err.absolute_path) or "row"
        errors.append(f"{where}: {err.message}")
    for key, spec in schema.get("properties", {}).items():
        if spec.get("format") == "date-time" and isinstance(row.get(key), str) and parse_ts(row[key]) is None:
            errors.append(f"{key}: invalid UTC timestamp {row[key]!r}")
    if dma_field and known_dmas is not None and isinstance(row.get(dma_field), str) and row[dma_field] not in known_dmas:
        errors.append(f"{dma_field}: unknown DMA {row[dma_field]!r} (not in dma_master)")
    return errors


def known_dma_ids(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT dma_id FROM dma_master")}


# ---------------------------------------------------------------- writers
def _flags(v: Any) -> str:
    if isinstance(v, list):
        return "|".join(v) if v else "ok"
    return v or "ok"


def _resolve_report_dma(conn: sqlite3.Connection, row: dict, known: set[str]) -> tuple[Optional[str], bool]:
    """dma_id_hint if valid, else gazetteer alias match on landmark+text. Ambiguous -> review."""
    hint = row.get("dma_id_hint")
    if hint in known:
        return hint, False
    hay = f"{row.get('landmark') or ''} {row.get('text') or ''}".lower()
    best: dict[str, int] = {}
    for lm in conn.execute("SELECT dma_id, landmark, aliases FROM landmarks"):
        for alias in [lm["landmark"], *(lm["aliases"] or "").split("|")]:
            a = (alias or "").strip().lower()
            if len(a) >= 3 and re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", hay):
                best[lm["dma_id"]] = max(best.get(lm["dma_id"], 0), len(a))
    if not best:
        return None, True
    top = max(best.values())
    winners = [d for d, n in best.items() if n == top]
    return (winners[0], False) if len(winners) == 1 else (None, True)


def write_row(conn: sqlite3.Connection, kind: str, row: dict[str, Any], source: str, known: set[str]) -> Optional[str]:
    """Insert one validated row; returns the row's timestamp (for the data clock) if any."""
    if kind == "dma_master":
        conn.execute("INSERT OR REPLACE INTO dma_master VALUES(?,?,?,?,?,?,?,?)",
                     (row["dma_id"], row["name"], row["zone_code"], row["centroid_lat"], row["centroid_lon"],
                      row.get("population_est"), row.get("pipe_km_est"), row.get("parent_dma_id")))
    elif kind == "landmark_gazetteer":
        conn.execute("INSERT OR REPLACE INTO landmarks VALUES(?,?,?,?,?,?)",
                     (row["landmark_id"], row["landmark"], row["aliases"], row["dma_id"], row["lat"], row["lon"]))
    elif kind == "crews":
        conn.execute("INSERT OR REPLACE INTO crews VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (row["crew_id"], row["crew_name"], row["crew_type"], row.get("assignee_role"), row["shift"],
                      row["shift_start"], row["shift_end"], row["status"], row.get("base_zone_code"),
                      row.get("max_jobs_per_shift", 1)))
    elif kind == "critical_sites":
        conn.execute("INSERT OR REPLACE INTO critical_sites VALUES(?,?,?,?,?,?)",
                     (row["site_id"], row["name"], row["site_type"], row["dma_id"], row["lat"], row["lon"]))
    elif kind == "dma_metrics":
        conn.execute(
            "INSERT INTO dma_metrics(dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl,"
            " data_quality_flags, ground_truth_tag, source, observed_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (row["dma_id"], row["ts"], row["metered_consumption_kl"], row["night_flow_kl_h"], row.get("inflow_kl"),
             _flags(row.get("data_quality_flags")), row.get("ground_truth_tag"), source, row["ts"]))
        return row["ts"]
    elif kind == "citizen_reports":
        dma, review = _resolve_report_dma(conn, row, known)
        conn.execute("INSERT OR REPLACE INTO reports VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (row["report_id"], row["ts"], row["channel"], row["text"], row["language"], row.get("landmark"),
                      row.get("dma_id_hint"), row.get("lat"), row.get("lon"), row.get("duplicate_of"),
                      dma, int(review), source))
        return row["ts"]
    elif kind == "work_orders":
        conn.execute("INSERT OR REPLACE INTO work_orders VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                     (row["wo_id"], row["dma_id"], row["opened_at"], row["type"], row["status"],
                      row.get("priority_hint"), row.get("sla_hours_remaining"), row.get("assignee_role"),
                      row.get("closed_at"), row.get("resolution_code"), row.get("notes")))
        return row["opened_at"]
    elif kind == "pressure_events":
        conn.execute("INSERT OR REPLACE INTO pressure_events VALUES(?,?,?,?,?,?,?,?)",
                     (row["event_id"], row["dma_id"], row["ts_start"], row.get("ts_end"), row["severity"],
                      row["pressure_kpa"], row.get("sensor_id"), row.get("feed_status")))
        return row.get("ts_end") or row["ts_start"]
    return None


def ingest_rows(conn: sqlite3.Connection, data_dir: Path, kind: str, rows: Iterable[dict[str, Any]],
                source: str = "original") -> IngestReport:
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}; expected one of {sorted(KINDS)}")
    schema = load_schema(data_dir, KINDS[kind][0])
    known = known_dma_ids(conn) if kind != "dma_master" else None
    report = IngestReport(kind=kind, source=source)
    max_ts: Optional[str] = None
    for i, raw in enumerate(rows, start=1):
        row = coerce_row(raw, schema)
        errors = validate_row(row, schema, known, NEEDS_KNOWN_DMA.get(kind))
        if errors:
            reason = "; ".join(errors)
            report.rejected += 1
            report.rejects.append(RejectRow(row_number=i, reason=reason, raw={k: v for k, v in raw.items() if k}))
            conn.execute("INSERT INTO ingest_rejects(kind, source, row_number, reason, raw) VALUES(?,?,?,?,?)",
                         (kind, source, i, reason, json.dumps(raw, ensure_ascii=False)))
            log.warning("ingest_reject", extra={"event": "ingest_reject", "kind": kind, "source": source,
                                                "row_number": i, "reason": reason})
            continue
        ts = write_row(conn, kind, row, source, known or set())
        if ts and (max_ts is None or ts > max_ts):
            max_ts = ts
        report.accepted += 1
    if max_ts:
        advance_as_of(conn, max_ts)
    bump_data_version(conn)
    conn.commit()
    log.info("ingest_done", extra={"event": "ingest_done", "kind": kind, "source": source,
                                   "accepted": report.accepted, "rejected": report.rejected})
    return report


def ingest_csv_file(conn, data_dir: Path, kind: str, path: Path, source: str) -> IngestReport:
    return ingest_rows(conn, data_dir, kind, read_csv(path), source=source)


def load_baseline(conn: sqlite3.Connection, data_dir: Path) -> list[IngestReport]:
    samples = data_dir / "samples"
    reports = [ingest_csv_file(conn, data_dir, k, samples / KINDS[k][1], "original") for k in BASELINE_ORDER]
    geo = samples / "dma_boundaries.geojson"
    if geo.is_file():
        fc = json.loads(geo.read_text(encoding="utf-8"))
        for feat in fc.get("features", []):
            dma = (feat.get("properties") or {}).get("dma_id")
            if dma:
                conn.execute("INSERT OR REPLACE INTO dma_boundaries VALUES(?,?)", (dma, json.dumps(feat["geometry"])))
    # Rejection demo: invalid_ingest.csv is run separately and every row must be rejected + logged.
    reports.append(ingest_csv_file(conn, data_dir, "dma_metrics", samples / "invalid_ingest.csv", "invalid_ingest"))
    set_state(conn, "global_ingest_status", "ok")
    set_state(conn, "baseline_loaded", "1")
    conn.commit()
    return reports


# ---------------------------------------------------------------- scenarios
SCENARIOS = {
    "A": "scenario_a_billing_spike",
    "B": "scenario_b_report_flood",
    "C": "scenario_c_stale_pressure",
    "D": "scenario_d_combined_stress",
    "E": "scenario_e_case_closure",
}


def _validate_json(data_dir: Path, schema_name: str, doc: dict) -> None:
    errors = [e.message for e in Draft202012Validator(load_schema(data_dir, schema_name)).iter_errors(doc)]
    if errors:
        raise ValueError(f"{schema_name}: " + "; ".join(errors))


def _apply_feed_status(conn: sqlite3.Connection, data_dir: Path, doc: dict, source: str) -> IngestReport:
    _validate_json(data_dir, "pressure_feed_status.schema.json", doc)
    rep = IngestReport(kind="pressure_feed_status", source=source)
    stamps = []
    for s in doc["sensors"]:
        conn.execute("INSERT OR REPLACE INTO sensor_status VALUES(?,?,?,?,?)",
                     (s["sensor_id"], s["dma_id"], s["feed_status"], s["last_live_at"], None))
        conn.execute("UPDATE pressure_events SET feed_status=? WHERE sensor_id=?", (s["feed_status"], s["sensor_id"]))
        stamps.append(s["last_live_at"])
        rep.accepted += 1
    for ov in doc["dma_metric_overlay"]:
        last = conn.execute(
            "SELECT * FROM dma_metrics WHERE dma_id=? AND ts<=? AND source!='overlay_flags' ORDER BY ts DESC, id DESC LIMIT 1",
            (ov["dma_id"], ov["ts"])).fetchone()
        if last is None:
            rep.notes.append(f"{ov['dma_id']}: no previous reading to carry forward; flags recorded only")
            continue
        # keep last known readings and their ORIGINAL observation timestamp; ts = when the flags apply
        conn.execute(
            "INSERT INTO dma_metrics(dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl,"
            " data_quality_flags, ground_truth_tag, source, observed_at) VALUES(?,?,?,?,?,?,NULL,'overlay_flags',?)",
            (ov["dma_id"], ov["ts"], last["metered_consumption_kl"], last["night_flow_kl_h"], last["inflow_kl"],
             _flags(ov["data_quality_flags"]), last["observed_at"] or last["ts"]))
        stamps.append(ov["ts"])
        rep.accepted += 1
    set_state(conn, "global_ingest_status", doc["global_ingest_status"])
    advance_as_of(conn, max(stamps) if stamps else None)
    bump_data_version(conn)
    conn.commit()
    return rep


def _apply_wo_update(conn: sqlite3.Connection, data_dir: Path, doc: dict, source: str) -> IngestReport:
    _validate_json(data_dir, "work_order_update.schema.json", doc)
    rep = IngestReport(kind="work_order_update", source=source)
    wo = conn.execute("SELECT * FROM work_orders WHERE wo_id=?", (doc["wo_id"],)).fetchone()
    if wo is None:
        raise ValueError(f"work order {doc['wo_id']} not found")
    changes = {k: doc.get(k) for k in ("status", "closed_at", "resolution_code", "notes") if k in doc}
    # merge by wo_id; assignee_role (owner) and all other fields are preserved
    conn.execute("UPDATE work_orders SET status=?, closed_at=COALESCE(?, closed_at),"
                 " resolution_code=COALESCE(?, resolution_code), notes=COALESCE(?, notes) WHERE wo_id=?",
                 (doc["status"], doc.get("closed_at"), doc.get("resolution_code"), doc.get("notes"), doc["wo_id"]))
    write_audit(conn, actor=f"system:{source}", entity_type="work_order", entity_id=doc["wo_id"],
                action="merge_update", from_status=wo["status"], to_status=doc["status"],
                details={**changes, "owner_preserved": wo["assignee_role"]})
    advance_as_of(conn, doc.get("closed_at"))
    # cases linked to this work order follow its closure
    if doc["status"] == "closed":
        for c in conn.execute("SELECT * FROM cases WHERE linked_wo_id=? AND status NOT IN ('closed')", (doc["wo_id"],)):
            conn.execute("UPDATE cases SET status='closed', resolution_code=?, updated_at=? WHERE case_id=?",
                         (doc.get("resolution_code"), doc.get("closed_at") or c["updated_at"], c["case_id"]))
            write_audit(conn, actor=f"system:{source}", entity_type="case", entity_id=c["case_id"],
                        action="close", from_status=c["status"], to_status="closed",
                        details={"reason": f"linked {doc['wo_id']} closed", **changes})
    rep.accepted = 1
    bump_data_version(conn)
    conn.commit()
    return rep


def replay_scenario(conn: sqlite3.Connection, data_dir: Path, scenario_id: str) -> list[IngestReport]:
    sid = scenario_id.upper()
    if sid not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario_id!r}; expected A-E")
    folder = data_dir / "scenarios" / SCENARIOS[sid]
    source = f"scenario_{sid}"
    out: list[IngestReport] = []
    if sid in ("A", "D"):
        out.append(ingest_csv_file(conn, data_dir, "dma_metrics", folder / "dma_metrics_overlay.csv", source))
    elif sid == "B":
        out.append(ingest_csv_file(conn, data_dir, "citizen_reports", folder / "citizen_reports_burst.csv", source))
        out.append(ingest_csv_file(conn, data_dir, "dma_metrics", folder / "dma_metrics_overlay.csv", source))
    elif sid == "C":
        doc = json.loads((folder / "pressure_feed_status.json").read_text(encoding="utf-8"))
        out.append(_apply_feed_status(conn, data_dir, doc, source))
    elif sid == "E":
        doc = json.loads((folder / "work_order_update.json").read_text(encoding="utf-8"))
        out.append(_apply_wo_update(conn, data_dir, doc, source))
        out.append(ingest_csv_file(conn, data_dir, "dma_metrics", folder / "dma_metrics_normalize.csv", source))
    write_audit(conn, actor="system:replay", entity_type="scenario", entity_id=sid, action="replay",
                details={"files": SCENARIOS[sid], "accepted": sum(r.accepted for r in out),
                         "rejected": sum(r.rejected for r in out)})
    conn.commit()
    return out
