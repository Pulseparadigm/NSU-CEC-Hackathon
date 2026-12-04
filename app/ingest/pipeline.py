"""One call to build the database: wipe -> baseline + generated history + data clock -> scenarios."""
from __future__ import annotations

import sqlite3
from typing import Any, Iterable

from .db import reset
from .loader import load_baseline
from .scenarios import get_as_of, replay


def rebuild(conn: sqlite3.Connection, history: bool = True, scenarios: Iterable[str] = (), wipe: bool = True) -> dict[str, Any]:
    """Wipe (optional) and load everything. Returns {baseline, scenarios, as_of} with IngestReports."""
    if wipe:
        reset(conn)
    summary: dict[str, Any] = {"baseline": load_baseline(conn, history=history)}
    summary["scenarios"] = {s.upper(): replay(conn, s) for s in scenarios}
    summary["as_of"] = get_as_of(conn)
    return summary
