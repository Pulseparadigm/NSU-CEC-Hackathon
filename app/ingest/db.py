"""SQLite store for ingested data (proposal for the team contract - Member A owns ingest tables).

Conventions
- Timestamps are ISO-8601 UTC strings (`2025-12-01T00:00:00Z`) so they sort as text.
- `source` on data rows: `original` (Data_Pack baseline), `generated` (history generator),
  `scenario_a`..`scenario_e` (replay overlays), `api` (POST /ingest).
- `data_quality_flags` is stored pipe-joined (`stale|estimated`), as in the CSV files.
- `ground_truth_tag` is NOT stored with the metrics. It goes to `validation_labels`, which
  only tests and the offline self-test read. Roles and fusion must never read that table.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from . import paths

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS dma_master (
    dma_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    zone_code TEXT NOT NULL,
    centroid_lat REAL NOT NULL,
    centroid_lon REAL NOT NULL,
    population_est INTEGER,
    pipe_km_est REAL,
    parent_dma_id TEXT,
    boundary_geojson TEXT               -- polygon geometry JSON when the data pack has one
);

CREATE TABLE IF NOT EXISTS dma_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dma_id TEXT NOT NULL REFERENCES dma_master(dma_id),
    ts TEXT NOT NULL,                   -- the time this row describes (daily rows at T00:00:00Z)
    metered_consumption_kl REAL,
    night_flow_kl_h REAL,
    inflow_kl REAL,
    data_quality_flags TEXT NOT NULL,   -- pipe-joined, e.g. 'ok' or 'stale|estimated'
    observed_at TEXT,                   -- when the values were really measured (differs from ts for stale carry-forward rows)
    source TEXT NOT NULL,               -- original | generated | scenario_x | api
    source_file TEXT,
    ingested_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_metrics_dma_ts ON dma_metrics(dma_id, ts);

CREATE TABLE IF NOT EXISTS validation_labels (  -- offline validation only; never an input to ranking
    dma_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    tag TEXT NOT NULL,
    source_file TEXT
);

CREATE TABLE IF NOT EXISTS citizen_reports (
    report_id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    channel TEXT NOT NULL,
    text TEXT NOT NULL,
    language TEXT NOT NULL,
    landmark TEXT,
    dma_id_hint TEXT,
    lat REAL,
    lon REAL,
    duplicate_of TEXT,
    source TEXT NOT NULL,
    source_file TEXT,
    ingested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS work_orders (
    wo_id TEXT PRIMARY KEY,
    dma_id TEXT NOT NULL REFERENCES dma_master(dma_id),
    opened_at TEXT NOT NULL,
    type TEXT NOT NULL,
    status TEXT NOT NULL,
    priority_hint TEXT,
    sla_hours_remaining REAL,
    assignee_role TEXT,                 -- NULL when the CSV says 'null' (unassigned)
    closed_at TEXT,
    resolution_code TEXT,
    notes TEXT,
    source TEXT NOT NULL,
    source_file TEXT,
    ingested_at TEXT NOT NULL,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS pressure_events (
    event_id TEXT PRIMARY KEY,
    dma_id TEXT NOT NULL REFERENCES dma_master(dma_id),
    ts_start TEXT NOT NULL,
    ts_end TEXT,                        -- NULL = still open
    severity TEXT NOT NULL,
    pressure_kpa REAL NOT NULL,
    sensor_id TEXT,
    feed_status TEXT,
    source TEXT NOT NULL,
    source_file TEXT,
    ingested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sensor_status (  -- latest known feed status per sensor (scenario C)
    sensor_id TEXT PRIMARY KEY,
    dma_id TEXT NOT NULL,
    feed_status TEXT NOT NULL,          -- live | stale | offline
    last_live_at TEXT,
    as_of TEXT,
    source TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS critical_sites (
    site_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    site_type TEXT NOT NULL,
    dma_id TEXT NOT NULL REFERENCES dma_master(dma_id),
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    source TEXT NOT NULL,
    source_file TEXT,
    ingested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS crews (
    crew_id TEXT PRIMARY KEY,
    crew_name TEXT NOT NULL,
    crew_type TEXT NOT NULL,
    assignee_role TEXT,
    shift TEXT NOT NULL,
    shift_start TEXT NOT NULL,
    shift_end TEXT NOT NULL,
    status TEXT NOT NULL,
    base_zone_code TEXT,
    max_jobs_per_shift INTEGER,
    source TEXT NOT NULL,
    source_file TEXT,
    ingested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS landmark_gazetteer (
    landmark_id TEXT PRIMARY KEY,
    landmark TEXT NOT NULL,
    aliases TEXT NOT NULL,              -- pipe-separated (Bangla / English / Banglish)
    dma_id TEXT NOT NULL REFERENCES dma_master(dma_id),
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    source TEXT NOT NULL,
    source_file TEXT,
    ingested_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS data_clock (    -- key/value state: 'as_of' (data time, not wall clock), 'global_ingest_status', 'last_scenario'
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wo_update_log (  -- field-level history of work-order merges (scenario E)
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    wo_id TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    source TEXT NOT NULL,
    changed_at TEXT NOT NULL            -- data time of the change (closed_at, else the data clock)
);

CREATE TABLE IF NOT EXISTS ingest_rejects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,                 -- target table
    source_file TEXT,
    row_number INTEGER,                 -- 1-based data row (header excluded)
    raw_json TEXT NOT NULL,             -- the row exactly as received
    reasons_json TEXT NOT NULL,         -- list of reasons
    rejected_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ingest_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    source_file TEXT,
    source TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    rejected INTEGER NOT NULL,
    ingested_at TEXT NOT NULL
);
"""

DATA_TABLES = (
    "dma_master",
    "dma_metrics",
    "validation_labels",
    "citizen_reports",
    "work_orders",
    "pressure_events",
    "sensor_status",
    "critical_sites",
    "crews",
    "landmark_gazetteer",
    "data_clock",
    "wo_update_log",
    "ingest_rejects",
    "ingest_log",
)


def connect(db_file: str | Path | None = None) -> sqlite3.Connection:
    """Open (and create if needed) the SQLite database. Use ':memory:' for tests."""
    target = str(db_file) if db_file is not None else str(paths.db_path())
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_SQL)
    return conn


def reset(conn: sqlite3.Connection) -> None:
    """Drop all data (clean DB for a scenario replay from scratch)."""
    for table in reversed(DATA_TABLES):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM sqlite_sequence")
    conn.commit()


def set_state(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO data_clock (key, value, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, now),
    )
    conn.commit()


def get_state(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM data_clock WHERE key = ?", (key,)).fetchone()
    return row[0] if row and row[0] is not None else default
