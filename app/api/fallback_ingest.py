"""Report -> DMA first-pass mapping, shared with Member A's loader (`app/ingest/loader.py` imports it by name).

The old built-in ingest and scenario replay that lived here were removed when the team moved to one
database layout and one ingest path (`app/ingest`, Member A). Member B's report role refines this mapping
(`app.roles.reports.role3.resolved_reports`). Do not rename `_resolve_report_dma`.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Optional


def _resolve_report_dma(conn: sqlite3.Connection, row: dict, known: set[str]) -> tuple[Optional[str], bool]:
    """dma_id_hint if valid, else gazetteer alias match on landmark+text. Ambiguous -> review."""
    hint = row.get("dma_id_hint")
    if hint in known:
        return hint, False
    hay = f"{row.get('landmark') or ''} {row.get('text') or ''}".lower()
    best: dict[str, int] = {}
    for lm in conn.execute("SELECT dma_id, landmark, aliases FROM landmarks"):
        for alias in [lm["landmark"], *(lm["aliases"] or "").split("|")]:
            a = (alias or "").strip().lower()
            if len(a) >= 3 and re.search(r"(?<!\w)" + re.escape(a) + r"(?!\w)", hay):
                best[lm["dma_id"]] = max(best.get(lm["dma_id"], 0), len(a))
    if not best:
        return None, True
    top = max(best.values())
    winners = [d for d, n in best.items() if n == top]
    return (winners[0], False) if len(winners) == 1 else (None, True)
