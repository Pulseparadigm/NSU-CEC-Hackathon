"""Load CSV/JSON rows into the shared SQLite schema (`app/db.py`): validate each row, insert
the good ones, write the rest to `ingest_rejects` with the reason and the raw row.

Contract with the API (`app/contracts.py`, called by `app/api/pipeline.py`):
- ingest_rows(conn, kind, rows, source)  -> IngestReport
- load_baseline(conn, data_dir)          -> list[IngestReport]   (baseline + 28-day history)
After every write: data clock forward (`advance_as_of`), `bump_data_version`, commit.
"""
from __future__ import annotations

import csv
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from app.contracts import IngestReport, RejectRow
from app.db import advance_as_of, bump_data_version

from . import paths
from .db import set_state
from .validate import format_ts, validate_row

log = logging.getLogger("ingest")

# Data kind (schema / Data_Pack name) -> table in the shared schema.
TABLES: dict[str, str] = {
    "dma_master": "dma_master",
    "dma_metrics": "dma_metrics",
    "citizen_reports": "reports",
    "work_orders": "work_orders",
    "pressure_events": "pressure_events",
    "critical_sites": "critical_sites",
    "crews": "crews",
    "landmark_gazetteer": "landmarks",
}

# Key per kind: a second row with the same key is rejected as a duplicate (never overwritten).
PRIMARY_KEYS: dict[str, tuple[str, ...]] = {
    "dma_master": ("dma_id",),
    "dma_metrics": ("dma_id", "ts"),
    "citizen_reports": ("report_id",),
    "work_orders": ("wo_id",),
    "pressure_events": ("event_id",),
    "critical_sites": ("site_id",),
    "crews": ("crew_id",),
    "landmark_gazetteer": ("landmark_id",),
}

# Which timestamp of an accepted row moves the data clock.
CLOCK_FIELDS = {"dma_metrics": "ts", "citizen_reports": "ts", "work_orders": "opened_at", "pressure_events": "ts_start"}

# Baseline load order: dma_master first (other files are checked against it).
BASELINE_FILES: tuple[tuple[str, str], ...] = (
    ("dma_master.csv", "dma_master"),
    ("landmark_gazetteer.csv", "landmark_gazetteer"),
    ("crews.csv", "crews"),
    ("critical_sites.csv", "critical_sites"),
    ("dma_metrics.csv", "dma_metrics"),
    ("citizen_reports.csv", "citizen_reports"),
    ("work_orders.csv", "work_orders"),
    ("pressure_events.csv", "pressure_events"),
)
INVALID_FILE = "invalid_ingest.csv"  # every row must be rejected and logged (source = invalid_ingest)


def now_utc() -> str:
    return format_ts(datetime.now(timezone.utc))


def known_dmas(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT dma_id FROM dma_master")}


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def _exists(conn: sqlite3.Connection, kind: str, row: dict[str, Any]) -> bool:
    keys = PRIMARY_KEYS[kind]
    where = " AND ".join(f"{k} = ?" for k in keys)
    return conn.execute(f"SELECT 1 FROM {TABLES[kind]} WHERE {where} LIMIT 1", [row[k] for k in keys]).fetchone() is not None


def _resolve_report(conn: sqlite3.Connection, row: dict[str, Any], dmas: set[str]) -> tuple[str | None, int]:
    """First-pass report -> DMA (valid dma_id_hint, else unique gazetteer alias match; ambiguous -> review).
    Member B's report role refines this; the shared helper lives in app/api/fallback_ingest.py."""
    from app.api.fallback_ingest import _resolve_report_dma

    dma, review = _resolve_report_dma(conn, row, dmas)
    return dma, int(review)


def _insert(conn: sqlite3.Connection, kind: str, row: dict[str, Any], source: str, dmas: set[str]) -> None:
    row = dict(row)
    table = TABLES[kind]
    if kind == "dma_metrics":
        tag = row.pop("ground_truth_tag", None)  # ground truth never goes into the metrics table
        if tag:
            conn.execute("INSERT INTO validation_labels (dma_id, ts, tag, source) VALUES (?, ?, ?, ?)",
                         (row["dma_id"], row["ts"], tag, source))
        row["data_quality_flags"] = "|".join(row.get("data_quality_flags") or ["ok"])
        row.setdefault("observed_at", row["ts"])
    if kind == "citizen_reports":
        row["resolved_dma_id"], row["review_flag"] = _resolve_report(conn, row, dmas)
    cols = _columns(conn, table)
    if "source" in cols:
        row["source"] = source
    names = [c for c in cols if c in row]
    conn.execute(f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
                 [row[c] for c in names])


def log_reject(conn, kind: str, source: str, row_number: int | None, raw: Any, reasons: list[str]) -> RejectRow:
    reason = "; ".join(reasons)
    raw_clean = {k: v for k, v in raw.items() if k is not None} if isinstance(raw, dict) else {"value": raw}
    conn.execute("INSERT INTO ingest_rejects (kind, source, row_number, reason, raw) VALUES (?, ?, ?, ?, ?)",
                 (kind, source, row_number, reason, json.dumps(raw_clean, ensure_ascii=False, default=str)))
    log.warning("ingest_reject", extra={"event": "ingest_reject", "kind": kind, "source": source,
                                        "row_number": row_number, "reason": reason})
    return RejectRow(row_number=row_number or 0, reason=reason, raw=raw_clean)


def ingest_rows(conn: sqlite3.Connection, kind: str, rows: Iterable[dict[str, Any]], source: str = "original") -> IngestReport:
    """Validate and insert rows of one kind. Bad rows go to ingest_rejects with reasons."""
    if kind not in TABLES:
        raise ValueError(f"unknown kind {kind!r}; expected one of {sorted(TABLES)}")
    report = IngestReport(kind=kind, source=source)
    dmas = known_dmas(conn)
    seen: set[tuple] = set()
    latest: str | None = None
    for i, raw in enumerate(rows, start=1):
        clean, reasons = validate_row(kind, raw, None if kind == "dma_master" else dmas)
        if clean is not None:
            key = tuple(clean.get(k) for k in PRIMARY_KEYS[kind])
            if key in seen or _exists(conn, kind, clean):
                reasons = [f"duplicate {'+'.join(PRIMARY_KEYS[kind])} {'/'.join(map(str, key))} already loaded"]
            seen.add(key)
        if reasons:
            report.rejected += 1
            report.rejects.append(log_reject(conn, kind, source, i, raw, reasons))
            continue
        _insert(conn, kind, clean, source, dmas)
        report.accepted += 1
        if kind == "dma_master":
            dmas.add(clean["dma_id"])
        ts = clean.get(CLOCK_FIELDS.get(kind, ""))
        if ts and (latest is None or ts > latest):
            latest = ts
    if latest and source not in ("generated",):
        advance_as_of(conn, latest)
    bump_data_version(conn)
    conn.commit()
    log.info("ingest_done", extra={"event": "ingest_done", "kind": kind, "source": source,
                                   "accepted": report.accepted, "rejected": report.rejected})
    return report


def read_csv(path: Path) -> list[dict[str, Any]]:
    with Path(path).open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def ingest_csv(conn: sqlite3.Connection, path: str | Path, kind: str, source: str = "original") -> IngestReport:
    return ingest_rows(conn, kind, read_csv(Path(path)), source=source)


def load_boundaries(conn: sqlite3.Connection, path: Path) -> int:
    """Store polygons from dma_boundaries.geojson in dma_boundaries. Returns polygons stored."""
    with path.open(encoding="utf-8") as fh:
        fc = json.load(fh)
    stored = 0
    for feat in fc.get("features", []):
        dma_id = (feat.get("properties") or {}).get("dma_id")
        geom = feat.get("geometry")
        if dma_id and geom:
            conn.execute("INSERT OR REPLACE INTO dma_boundaries (dma_id, geojson) VALUES (?, ?)", (dma_id, json.dumps(geom)))
            stored += 1
    conn.commit()
    return stored


def load_baseline(conn: sqlite3.Connection, data_dir: str | Path | None = None, history: bool = True) -> list[IngestReport]:
    """Load every baseline sample file, reject + log invalid_ingest.csv, generate the 28-day
    history (source='generated') and set the data clock. Contract function for the API."""
    from .db import ensure_schema
    from .history import generate_history
    from .scenarios import advance_clock, baseline_clock

    if data_dir is not None:
        paths.use_data_dir(data_dir)
    ensure_schema(conn)
    samples = paths.samples_dir()
    reports = [ingest_csv(conn, samples / name, kind, source="original") for name, kind in BASELINE_FILES]
    geo = samples / "dma_boundaries.geojson"
    if geo.exists():
        n = load_boundaries(conn, geo)
        reports.append(IngestReport(kind="dma_boundaries", accepted=n))
    reports.append(ingest_csv(conn, samples / INVALID_FILE, "dma_metrics", source="invalid_ingest"))
    if history:
        from .report_history import generate_report_history

        reports.append(generate_history(conn))
        rh = generate_report_history(conn)
        reports.append(IngestReport(kind="report_history", source="generated", accepted=rh["accepted"],
                                    rejected=rh["rejected"],
                                    notes=[f"{rh['version']}: background citizen reports in table report_history "
                                           f"({rh['clusters']} injected clusters); not in the live reports table"]))
    clock = advance_clock(conn, baseline_clock(conn))
    set_state(conn, "baseline_as_of", clock)
    set_state(conn, "global_ingest_status", "ok")
    set_state(conn, "baseline_loaded", "1")
    bump_data_version(conn)
    conn.commit()
    return reports
