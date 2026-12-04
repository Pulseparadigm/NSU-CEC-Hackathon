"""Offline self-test with Data_Pack/samples/holdout_injection.csv (not part of the normal load).

The holdout file gives only night flow for 2025-12-02. The other fields are filled
conservatively from each DMA's own baseline (median billed; inflow = billed + usual loss),
so a detection can only come from the night-flow value itself. The `ground_truth_tag`
column is stripped before injection and used only to score the result afterwards.
"""
from __future__ import annotations

import sqlite3
from statistics import median
from typing import Any

from . import paths
from .loader import ingest_rows, read_csv

SOURCE = "holdout_selftest"


def holdout_rows(conn: sqlite3.Connection) -> tuple[list[dict], dict[str, str]]:
    """Return (rows to inject without labels, {dma_id: expected tag})."""
    rows, labels = [], {}
    for h in read_csv(paths.samples_dir() / "holdout_injection.csv"):
        hist = conn.execute(
            "SELECT metered_consumption_kl, inflow_kl FROM dma_metrics WHERE dma_id = ? AND ts < ?"
            " AND data_quality_flags = 'ok' ORDER BY ts DESC LIMIT 28", (h["dma_id"], h["ts"])
        ).fetchall()
        billed = median(r[0] for r in hist)
        loss = median(r[1] - r[0] for r in hist)
        rows.append({"dma_id": h["dma_id"], "ts": h["ts"], "metered_consumption_kl": f"{billed:.1f}",
                     "night_flow_kl_h": h["night_flow_kl_h"], "inflow_kl": f"{billed + loss:.1f}",
                     "data_quality_flags": "ok"})
        labels[h["dma_id"]] = h["ground_truth_tag"]
    return rows, labels


def run_selftest(conn: sqlite3.Connection) -> dict[str, Any]:
    """Inject the holdout rows and check Role 1. Use on a scratch DB, not the live one."""
    from app.roles import temporal

    rows, labels = holdout_rows(conn)
    ingest_rows(conn, "dma_metrics", rows, source=SOURCE, source_file="samples/holdout_injection.csv")
    as_of = max(r["ts"] for r in rows)
    results = []
    for dma_id, expected in labels.items():
        out = temporal.assess_dma(conn, dma_id, as_of)
        flagged = out["details"].get("suspected_loss", False)
        should_flag = expected == "physical_leak_onset"
        results.append({"dma_id": dma_id, "expected": expected, "pattern": out["pattern"], "score": out["score"],
                        "night_z": out["details"].get("night_z"), "pass": flagged == should_flag})
    return {"as_of": as_of, "results": results, "passed": all(r["pass"] for r in results)}
