"""SQLite storage: shared schema (agreed contract) + connection helpers.

Conventions:
- timestamps are ISO-8601 UTC strings ending in Z (same as the Data_Pack);
- data_quality_flags stored pipe-separated ("stale|estimated");
- dma_metrics.source = original | generated | scenario_<X> | overlay_flags;
  dma_metrics.observed_at keeps the original observation time (scenario C keeps last known readings);
- app_state holds the as-of data clock and other small key/values.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS dma_master (
  dma_id TEXT PRIMARY KEY, name TEXT NOT NULL, zone_code TEXT NOT NULL,
  centroid_lat REAL NOT NULL, centroid_lon REAL NOT NULL,
  population_est INTEGER, pipe_km_est REAL, parent_dma_id TEXT,
  boundary_geojson TEXT              -- geometry JSON, kept in sync with dma_boundaries by triggers (Member B reads this)
);
CREATE TABLE IF NOT EXISTS dma_boundaries (
  dma_id TEXT PRIMARY KEY, geojson TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dma_metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  dma_id TEXT NOT NULL, ts TEXT NOT NULL,
  metered_consumption_kl REAL, night_flow_kl_h REAL, inflow_kl REAL,
  data_quality_flags TEXT NOT NULL DEFAULT 'ok',
  ground_truth_tag TEXT,               -- offline validation only: NEVER read by roles/fusion
  source TEXT NOT NULL DEFAULT 'original',
  observed_at TEXT,
  ingested_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX IF NOT EXISTS ix_metrics_dma_ts ON dma_metrics(dma_id, ts);
CREATE TABLE IF NOT EXISTS reports (
  report_id TEXT PRIMARY KEY, ts TEXT NOT NULL, channel TEXT, text TEXT, language TEXT,
  landmark TEXT, dma_id_hint TEXT, lat REAL, lon REAL, duplicate_of TEXT,
  resolved_dma_id TEXT, review_flag INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'original'
);
CREATE TABLE IF NOT EXISTS work_orders (
  wo_id TEXT PRIMARY KEY, dma_id TEXT NOT NULL, opened_at TEXT NOT NULL, type TEXT, status TEXT,
  priority_hint TEXT, sla_hours_remaining REAL, assignee_role TEXT,
  closed_at TEXT, resolution_code TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS pressure_events (
  event_id TEXT PRIMARY KEY, dma_id TEXT NOT NULL, ts_start TEXT NOT NULL, ts_end TEXT,
  severity TEXT, pressure_kpa REAL, sensor_id TEXT, feed_status TEXT
);
CREATE TABLE IF NOT EXISTS sensor_status (
  sensor_id TEXT PRIMARY KEY, dma_id TEXT NOT NULL, feed_status TEXT NOT NULL,
  last_live_at TEXT, updated_as_of TEXT
);
CREATE TABLE IF NOT EXISTS critical_sites (
  site_id TEXT PRIMARY KEY, name TEXT, site_type TEXT, dma_id TEXT, lat REAL, lon REAL
);
CREATE TABLE IF NOT EXISTS crews (
  crew_id TEXT PRIMARY KEY, crew_name TEXT, crew_type TEXT, assignee_role TEXT, shift TEXT,
  shift_start TEXT, shift_end TEXT, status TEXT, base_zone_code TEXT, max_jobs_per_shift INTEGER
);
CREATE TABLE IF NOT EXISTS landmarks (
  landmark_id TEXT PRIMARY KEY, landmark TEXT, aliases TEXT, dma_id TEXT, lat REAL, lon REAL
);
CREATE TABLE IF NOT EXISTS ingest_rejects (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  kind TEXT NOT NULL, source TEXT, row_number INTEGER, reason TEXT NOT NULL, raw TEXT
);
CREATE TABLE IF NOT EXISTS cases (
  case_id TEXT PRIMARY KEY, dma_id TEXT NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL,
  owner TEXT NOT NULL, assignee TEXT, next_step TEXT, priority TEXT NOT NULL,
  linked_wo_id TEXT, resolution_code TEXT, snapshot TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, as_of TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
  audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL, as_of TEXT, actor TEXT NOT NULL,
  entity_type TEXT NOT NULL, entity_id TEXT NOT NULL, action TEXT NOT NULL,
  from_status TEXT, to_status TEXT, details TEXT
);
CREATE TABLE IF NOT EXISTS rank_snapshot (
  dma_id TEXT PRIMARY KEY, priority_score REAL NOT NULL, rank INTEGER, as_of TEXT
);
CREATE TABLE IF NOT EXISTS app_state (
  key TEXT PRIMARY KEY, value TEXT
);
-- Read-only alias: Member B's fusion adapter recognises the shared layout by this name and then
-- uses the connection as-is (no copy). Writers must use app_state / get_state / set_state.
CREATE VIEW IF NOT EXISTS data_clock AS SELECT key, value FROM app_state;
"""

DATA_TABLES = (
    "dma_master", "dma_boundaries", "dma_metrics", "reports", "work_orders", "pressure_events",
    "sensor_status", "critical_sites", "crews", "landmarks", "ingest_rejects", "cases",
    "audit_log", "rank_snapshot", "app_state",
)


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


BOUNDARY_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS trg_boundary_ins AFTER INSERT ON dma_boundaries
BEGIN UPDATE dma_master SET boundary_geojson = NEW.geojson WHERE dma_id = NEW.dma_id; END;
CREATE TRIGGER IF NOT EXISTS trg_boundary_upd AFTER UPDATE OF geojson ON dma_boundaries
BEGIN UPDATE dma_master SET boundary_geojson = NEW.geojson WHERE dma_id = NEW.dma_id; END;
CREATE TRIGGER IF NOT EXISTS trg_boundary_del AFTER DELETE ON dma_boundaries
BEGIN UPDATE dma_master SET boundary_geojson = NULL WHERE dma_id = OLD.dma_id; END;
CREATE TRIGGER IF NOT EXISTS trg_master_ins AFTER INSERT ON dma_master
BEGIN UPDATE dma_master SET boundary_geojson = (SELECT geojson FROM dma_boundaries WHERE dma_id = NEW.dma_id)
      WHERE dma_id = NEW.dma_id; END;
"""


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    # migrate databases created before boundary_geojson existed (e.g. an old Docker volume)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(dma_master)")}
    if "boundary_geojson" not in cols:
        conn.execute("ALTER TABLE dma_master ADD COLUMN boundary_geojson TEXT")
        conn.execute("UPDATE dma_master SET boundary_geojson = "
                     "(SELECT geojson FROM dma_boundaries b WHERE b.dma_id = dma_master.dma_id)")
    conn.executescript(BOUNDARY_TRIGGERS)
    conn.commit()


def reset_all(conn: sqlite3.Connection) -> None:
    """Wipe all data. The data version keeps counting up (other worker processes compare it to decide
    whether their cached queue is still valid) and the resilience switches (`res.*`) survive a reset."""
    old_version = int(get_state(conn, "data_version", "0") or 0)
    keep = [(r["key"], r["value"]) for r in conn.execute("SELECT key, value FROM app_state WHERE key LIKE 'res.%'")]
    for t in DATA_TABLES:
        conn.execute(f"DELETE FROM {t}")
    conn.execute("DELETE FROM sqlite_sequence")
    for k, v in keep:
        set_state(conn, k, v)
    set_state(conn, "data_version", str(old_version + 1))
    conn.commit()
    LOCAL_BUMPS[0] += 1


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def get_state(conn: sqlite3.Connection, key: str, default: Optional[str] = None) -> Optional[str]:
    row = conn.execute("SELECT value FROM app_state WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_state(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO app_state(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value if isinstance(value, str) or value is None else json.dumps(value)),
    )


LOCAL_BUMPS = [0]  # bumped by every writer in THIS process; lets the queue cache skip stale reads of data_version


def bump_data_version(conn: sqlite3.Connection) -> int:
    v = int(get_state(conn, "data_version", "0") or 0) + 1
    set_state(conn, "data_version", str(v))
    LOCAL_BUMPS[0] += 1
    return v


def data_version(conn: sqlite3.Connection) -> int:
    return int(get_state(conn, "data_version", "0") or 0)


def get_as_of(conn: sqlite3.Connection) -> Optional[str]:
    return get_state(conn, "as_of")


def advance_as_of(conn: sqlite3.Connection, ts: Optional[str]) -> Optional[str]:
    """Move the data clock forward (never backward)."""
    cur = get_as_of(conn)
    if ts and (cur is None or ts > cur):
        set_state(conn, "as_of", ts)
        return ts
    return cur
