"""Copy of SCHEMA from app/db.py on branch c/app-ops (Member C), kept only so the adapter can be tested before
the branches are merged. After the merge the tests import app.db.SCHEMA and this file can be deleted."""
C_SCHEMA = """
CREATE TABLE IF NOT EXISTS dma_master (
  dma_id TEXT PRIMARY KEY, name TEXT NOT NULL, zone_code TEXT NOT NULL,
  centroid_lat REAL NOT NULL, centroid_lon REAL NOT NULL,
  population_est INTEGER, pipe_km_est REAL, parent_dma_id TEXT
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
"""
