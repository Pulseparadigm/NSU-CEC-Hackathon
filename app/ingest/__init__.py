"""Ingest layer (Member A): schema validation, reject + log, history generator, scenario replay.

Contract functions picked up automatically by the API (`app/api/pipeline.py`, `app/contracts.py`):
  load_baseline(conn, data_dir) -> list[IngestReport]
  ingest_rows(conn, kind, rows, source) -> IngestReport
  replay_scenario(conn, data_dir, scenario_id) -> list[IngestReport]
"""
from .db import connect, ensure_schema, get_state, reset, set_state
from .history import generate_history
from .loader import ingest_csv, ingest_rows, load_baseline, load_boundaries
from .pipeline import rebuild
from .scenarios import SCENARIOS, advance_clock, get_as_of, replay, replay_scenario
from .validate import validate_row

__all__ = [
    "connect", "ensure_schema", "get_state", "reset", "set_state", "generate_history", "ingest_csv",
    "ingest_rows", "load_baseline", "load_boundaries", "rebuild", "SCENARIOS", "advance_clock",
    "get_as_of", "replay", "replay_scenario", "validate_row",
]
