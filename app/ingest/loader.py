"""Load CSV/JSON rows into SQLite: validate each row, insert the good ones, log the rest.

Public entry points
- ingest_rows(conn, kind, rows, source, source_file)  -> IngestResult   (any iterable of dicts)
- ingest_csv(conn, path, kind, source)                -> IngestResult
- load_baseline(conn, data_dir=None)                  -> dict[file -> IngestResult]
"""
from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import paths
from .validate import format_ts, validate_row

# Primary key per table (dma_metrics uses dma_id+ts: one reading per DMA per timestamp).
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

# Baseline load order: dma_master first (other files are checked against it).
BASELINE_FILES: tuple[tuple[str, str], ...] = (
    ("dma_master.csv", "dma_master"),
    ("dma_metrics.csv", "dma_metrics"),
    ("citizen_reports.csv", "citizen_reports"),
    ("work_orders.csv", "work_orders"),
    ("pressure_events.csv", "pressure_events"),
    ("critical_sites.csv", "critical_sites"),
    ("crews.csv", "crews"),
    ("landmark_gazetteer.csv", "landmark_gazetteer"),
    ("invalid_ingest.csv", "dma_metrics"),  # every row must be rejected and logged
)


@dataclass
class IngestResult:
    kind: str
    source_file: str | None
    accepted: int = 0
    rejected: int = 0
    rejects: list[dict[str, Any]] = field(default_factory=list)  # {row_number, raw, reasons}

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "source_file": self.source_file,
            "accepted": self.accepted,
            "rejected": self.rejected,
            "rejects": self.rejects,
        }


def now_utc() -> str:
    return format_ts(datetime.now(timezone.utc))


def known_dmas(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT dma_id FROM dma_master")}


def _table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def _exists(conn: sqlite3.Connection, kind: str, row: dict[str, Any]) -> bool:
    keys = PRIMARY_KEYS.get(kind)
    if not keys:
        return False
    where = " AND ".join(f"{k} = ?" for k in keys)
    return conn.execute(f"SELECT 1 FROM {kind} WHERE {where} LIMIT 1", [row[k] for k in keys]).fetchone() is not None


def _log_reject(conn, kind, source_file, row_number, raw, reasons, ts) -> None:
    conn.execute(
        "INSERT INTO ingest_rejects (kind, source_file, row_number, raw_json, reasons_json, rejected_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (kind, source_file, row_number, json.dumps(raw, ensure_ascii=False, default=str),
         json.dumps(reasons, ensure_ascii=False), ts),
    )


def _insert(conn: sqlite3.Connection, kind: str, row: dict[str, Any], source: str, source_file: str | None, ts: str) -> None:
    row = dict(row)
    if kind == "dma_metrics":
        tag = row.pop("ground_truth_tag", None)
        if tag:
            conn.execute(
                "INSERT INTO validation_labels (dma_id, ts, tag, source_file) VALUES (?, ?, ?, ?)",
                (row["dma_id"], row["ts"], tag, source_file),
            )
        row["data_quality_flags"] = "|".join(row.get("data_quality_flags") or [])
        row.setdefault("observed_at", row["ts"])
    cols = _table_columns(conn, kind)
    if "source" in cols:
        row["source"] = source
    if "source_file" in cols:
        row["source_file"] = source_file
    if "ingested_at" in cols:
        row["ingested_at"] = ts
    names = [c for c in cols if c in row]
    conn.execute(
        f"INSERT INTO {kind} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
        [row[c] for c in names],
    )


def ingest_rows(
    conn: sqlite3.Connection,
    kind: str,
    rows: Iterable[dict[str, Any]],
    source: str = "original",
    source_file: str | None = None,
) -> IngestResult:
    """Validate and insert rows of one kind. Bad rows go to ingest_rejects with reasons."""
    if kind not in PRIMARY_KEYS:
        raise ValueError(f"unknown ingest kind {kind!r}; expected one of {sorted(PRIMARY_KEYS)}")
    result = IngestResult(kind=kind, source_file=source_file)
    ts = now_utc()
    dmas = None if kind == "dma_master" else known_dmas(conn)
    seen: set[tuple] = set()
    for i, raw in enumerate(rows, start=1):
        clean, reasons = validate_row(kind, raw, dmas)
        if clean is not None:
            key = tuple(clean.get(k) for k in PRIMARY_KEYS[kind])
            if key in seen or _exists(conn, kind, clean):
                reasons = [f"duplicate {'+'.join(PRIMARY_KEYS[kind])} {'/'.join(map(str, key))} already loaded"]
            seen.add(key)
        if reasons:
            result.rejected += 1
            result.rejects.append({"row_number": i, "raw": raw, "reasons": reasons})
            _log_reject(conn, kind, source_file, i, raw, reasons, ts)
            continue
        _insert(conn, kind, clean, source, source_file, ts)
        result.accepted += 1
    conn.execute(
        "INSERT INTO ingest_log (kind, source_file, source, accepted, rejected, ingested_at) VALUES (?, ?, ?, ?, ?, ?)",
        (kind, source_file, source, result.accepted, result.rejected, ts),
    )
    conn.commit()
    return result


def read_csv(path: Path) -> list[dict[str, Any]]:
    with Path(path).open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _rel(path: Path) -> str:
    """Path relative to the data dir, with forward slashes (same string on every OS)."""
    try:
        return Path(path).resolve().relative_to(paths.data_dir().resolve()).as_posix()
    except ValueError:
        return Path(path).name


def ingest_csv(conn: sqlite3.Connection, path: str | Path, kind: str, source: str = "original") -> IngestResult:
    path = Path(path)
    return ingest_rows(conn, kind, read_csv(path), source=source, source_file=_rel(path))


def load_boundaries(conn: sqlite3.Connection, path: Path) -> int:
    """Attach polygon geometry from dma_boundaries.geojson to dma_master. Returns polygons stored."""
    with path.open(encoding="utf-8") as fh:
        fc = json.load(fh)
    stored = 0
    for feat in fc.get("features", []):
        dma_id = (feat.get("properties") or {}).get("dma_id")
        geom = feat.get("geometry")
        if dma_id and geom:
            cur = conn.execute(
                "UPDATE dma_master SET boundary_geojson = ? WHERE dma_id = ?", (json.dumps(geom), dma_id)
            )
            stored += cur.rowcount
    conn.commit()
    return stored


def load_baseline(conn: sqlite3.Connection, data_dir: str | Path | None = None) -> dict[str, IngestResult]:
    """Load every baseline sample file (and invalid_ingest.csv, which must be fully rejected)."""
    samples = Path(data_dir) / "samples" if data_dir else paths.samples_dir()
    results: dict[str, IngestResult] = {}
    for filename, kind in BASELINE_FILES:
        results[filename] = ingest_csv(conn, samples / filename, kind, source="original")
    geo = samples / "dma_boundaries.geojson"
    if geo.exists():
        load_boundaries(conn, geo)
    return results
