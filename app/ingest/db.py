"""Database access for Member A's code, on the SHARED schema in `app/db.py` (owned by Member C).

Member A only adds what the shared schema does not have:
- `validation_labels`: `ground_truth_tag` values are moved here on ingest (the shared
  `dma_metrics.ground_truth_tag` column is left NULL), so roles and fusion cannot read
  ground truth by accident. Only tests and the holdout self-test read this table.
- `report_history`: 28 days of generated background citizen reports (kept out of the live
  `reports` table) and `normal_report_rate()` for Member B's Role 3 (see report_history.py).
- read-only compatibility views `citizen_reports` (-> reports) and `landmark_gazetteer`
  (-> landmarks), for code written against the Data_Pack file names.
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
CREATE VIEW IF NOT EXISTS citizen_reports AS SELECT * FROM reports;
CREATE VIEW IF NOT EXISTS landmark_gazetteer AS SELECT * FROM landmarks;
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
