"""Database access for Member A's code, on the SHARED schema in `app/db.py` (owned by Member C).

Member A only adds what the shared schema does not have:
- `validation_labels`: `ground_truth_tag` values are moved here on ingest (the shared
  `dma_metrics.ground_truth_tag` column is left NULL), so roles and fusion cannot read
  ground truth by accident. Only tests and the holdout self-test read this table.
- `report_history`: 28 days of generated background citizen reports (kept out of the live
  `reports` table) and `normal_report_rate()` for Member B's Role 3 (see report_history.py).
- compatibility views `citizen_reports` (-> reports; inserts are passed through to reports)
  and `landmark_gazetteer` (-> landmarks), with the old extra columns (source_file,
  ingested_at) as NULL, so code written against A's first schema (Member B) keeps working.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from app import db as shared

from . import paths

EXTRA_SQL = """
CREATE TABLE IF NOT EXISTS validation_labels (  -- offline validation only; never an input to ranking
    dma_id TEXT NOT NULL,
    ts TEXT NOT NULL,
    tag TEXT NOT NULL,
    source TEXT
);
CREATE TABLE IF NOT EXISTS report_history (  -- generated background reports (NOT live reports; see report_history.py)
    report_id TEXT PRIMARY KEY, ts TEXT NOT NULL, channel TEXT, text TEXT, language TEXT, landmark TEXT,
    dma_id_hint TEXT, lat REAL, lon REAL, duplicate_of TEXT,
    dma_id TEXT NOT NULL, category TEXT, source TEXT NOT NULL DEFAULT 'generated'
);
CREATE INDEX IF NOT EXISTS ix_report_history_dma ON report_history(dma_id, ts);
DROP VIEW IF EXISTS citizen_reports;
CREATE VIEW citizen_reports AS
    SELECT report_id, ts, channel, text, language, landmark, dma_id_hint, lat, lon, duplicate_of,
           resolved_dma_id, review_flag, source, NULL AS source_file, NULL AS ingested_at
    FROM reports;
CREATE TRIGGER IF NOT EXISTS citizen_reports_insert INSTEAD OF INSERT ON citizen_reports
BEGIN
    INSERT INTO reports (report_id, ts, channel, text, language, landmark, dma_id_hint, lat, lon, duplicate_of,
                         resolved_dma_id, review_flag, source)
    VALUES (NEW.report_id, NEW.ts, NEW.channel, NEW.text, NEW.language, NEW.landmark, NEW.dma_id_hint, NEW.lat,
            NEW.lon, NEW.duplicate_of, NEW.resolved_dma_id, COALESCE(NEW.review_flag, 0), COALESCE(NEW.source, 'original'));
END;
DROP VIEW IF EXISTS landmark_gazetteer;
CREATE VIEW landmark_gazetteer AS
    SELECT landmark_id, landmark, aliases, dma_id, lat, lon, NULL AS source, NULL AS source_file, NULL AS ingested_at
    FROM landmarks;
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    shared.init_schema(conn)
    conn.executescript(EXTRA_SQL)
    conn.commit()


def connect(db_file: str | Path | None = None) -> sqlite3.Connection:
    """Open the shared database (default: settings DB_PATH). Use ':memory:' for tests."""
    conn = shared.connect(Path(db_file) if db_file is not None else paths.db_path())
    ensure_schema(conn)
    return conn


def reset(conn: sqlite3.Connection) -> None:
    """Wipe all data (clean DB for a replay from scratch)."""
    ensure_schema(conn)
    shared.reset_all(conn)
    conn.execute("DELETE FROM validation_labels")
    conn.execute("DELETE FROM report_history")
    conn.commit()


def set_state(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    shared.set_state(conn, key, value)
    conn.commit()


def get_state(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    return shared.get_state(conn, key, default)
