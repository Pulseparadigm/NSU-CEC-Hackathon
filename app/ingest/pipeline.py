"""One call to build the database: baseline -> generated history -> data clock -> scenarios."""
from __future__ import annotations

import sqlite3
from typing import Any, Iterable

from .db import reset, set_state
from .history import generate_history
from .loader import load_baseline
from .scenarios import advance_clock, baseline_clock, replay


def rebuild(conn: sqlite3.Connection, history: bool = True, scenarios: Iterable[str] = (), wipe: bool = True) -> dict[str, Any]:
    """Wipe (optional) and load everything. Returns a summary for logs / the API."""
    if wipe:
        reset(conn)
    summary: dict[str, Any] = {"baseline": {k: v.as_dict() for k, v in load_baseline(conn).items()}}
    if history:
        summary["history"] = generate_history(conn).as_dict()
    set_state(conn, "global_ingest_status", "ok")
    summary["as_of"] = advance_clock(conn, baseline_clock(conn))
    set_state(conn, "baseline_as_of", summary["as_of"])  # reference time for snapshot values such as SLA hours
    summary["scenarios"] = [replay(conn, s) for s in scenarios]
    if summary["scenarios"]:
        summary["as_of"] = summary["scenarios"][-1]["as_of"]
    return summary
