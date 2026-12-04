"""Ingest layer (Member A): schema validation, reject + log, SQLite store, history, scenario replay."""
from .db import connect, get_state, reset, set_state
from .history import generate_history
from .loader import IngestResult, ingest_csv, ingest_rows, load_baseline, load_boundaries
from .pipeline import rebuild
from .scenarios import SCENARIOS, advance_clock, get_as_of, replay
from .validate import validate_row

__all__ = [
    "connect", "get_state", "reset", "set_state", "generate_history", "IngestResult", "ingest_csv",
    "ingest_rows", "load_baseline", "load_boundaries", "rebuild", "SCENARIOS", "advance_clock",
    "get_as_of", "replay", "validate_row",
]
