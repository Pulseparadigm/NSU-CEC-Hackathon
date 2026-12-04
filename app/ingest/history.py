"""History generator: extend each DMA to a 28-day daily baseline.

The Data_Pack has only 1-4 days per DMA, too short for an own-baseline test. This module
creates synthetic daily rows BEFORE each DMA's first original row, so every DMA has
`days` daily rows ending on its last original baseline day (2025-12-01).

Model (per DMA, anchored on its first original row that is not flagged billing_batch):
  metered  = M * weekday_factor * (1 + N(0, 1.2%))     Fri 0.97, Sat 0.985 (Dhaka weekend)
  loss     = L * (1 + N(0, 6%))                          L = anchor inflow - anchor metered (small, steady)
  inflow   = metered + loss
  night    = N * (1 + N(0, 2%))                          kept below inflow / 24
Injected events (so the detectors can be tested on more than the Data_Pack examples):
  - DMA-BRD-005 2025-11-15  billing batch: metered +30 %, inflow flat, flag billing_batch
  - DMA-MOT-012 2025-11-10..13  short leak, repaired on 11-14: night flow +35 %, loss up
  - DMA-UTT-011 2025-11-20 flag `estimated`; DMA-MDP-019 2025-11-22 flag `interpolated`
Event labels go to `validation_labels` (never into the metrics) like the original tags.
Rows are labelled source='generated'; original rows are never changed. Fixed seed per
DMA, so the same history is produced on every machine.
"""
from __future__ import annotations

import csv
import zlib
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from app.contracts import IngestReport

from .loader import ingest_rows
from .validate import parse_ts

GENERATOR_VERSION = "history_v1"
HISTORY_DAYS = 28
WEEKDAY_FACTOR = {4: 0.97, 5: 0.985}  # Friday, Saturday


def _day_ts(d: date) -> str:
    return f"{d.isoformat()}T00:00:00Z"


def _anchors(conn) -> dict[str, dict]:
    """First original daily row per DMA (skipping billing-batch rows) + first and last original day."""
    out: dict[str, dict] = {}
    rows = conn.execute(
        "SELECT dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, data_quality_flags"
        " FROM dma_metrics WHERE source = 'original' AND ts LIKE '%T00:00:00Z' ORDER BY dma_id, ts"
    ).fetchall()
    for r in rows:
        day = parse_ts(r["ts"]).date()
        info = out.setdefault(r["dma_id"], {"first_day": day, "last_day": day, "anchor": None})
        info["last_day"] = day
        if info["anchor"] is None and "billing_batch" not in r["data_quality_flags"].split("|") and r["inflow_kl"]:
            info["anchor"] = dict(r)
    return out


def _events(dma_id: str, d: date) -> tuple[str | None, str | None]:
    """(event kind, label) for an injected event on this DMA/day."""
    if dma_id == "DMA-BRD-005" and d == date(2025, 11, 15):
        return "billing_batch", "billing_batch_artifact"
    if dma_id == "DMA-MOT-012" and date(2025, 11, 10) <= d <= date(2025, 11, 13):
        return "leak", "physical_leak_onset" if d == date(2025, 11, 10) else "physical_leak"
    if dma_id == "DMA-MOT-012" and d == date(2025, 11, 14):
        return None, "leak_repaired"
    if dma_id == "DMA-UTT-011" and d == date(2025, 11, 20):
        return "estimated", None
    if dma_id == "DMA-MDP-019" and d == date(2025, 11, 22):
        return "interpolated", None
    return None, None


def build_history(conn, days: int = HISTORY_DAYS) -> list[dict]:
    """Return generated rows (CSV-style dicts) for all DMAs. Does not write anything."""
    rows: list[dict] = []
    for dma_id, info in sorted(_anchors(conn).items()):
        a = info["anchor"]
        if a is None:
            continue
        rng = np.random.default_rng(zlib.crc32(f"{GENERATOR_VERSION}:{dma_id}".encode()))
        m0, n0 = a["metered_consumption_kl"], a["night_flow_kl_h"]
        loss0 = max(a["inflow_kl"] - m0, 1.0)
        start = info["last_day"] - timedelta(days=days - 1)
        d = start
        while d < info["first_day"]:
            metered = m0 * WEEKDAY_FACTOR.get(d.weekday(), 1.0) * (1 + rng.normal(0, 0.012))
            loss = max(loss0 * (1 + rng.normal(0, 0.06)), 0.5)
            night = n0 * (1 + rng.normal(0, 0.02))
            flags = ["ok"]
            kind, label = _events(dma_id, d)
            if kind == "billing_batch":
                metered *= 1.30          # billed jumps, water in the pipes does not
                inflow = m0 * WEEKDAY_FACTOR.get(d.weekday(), 1.0) + loss
                flags = ["billing_batch"]
            elif kind == "leak":
                extra_night = n0 * 0.35
                night += extra_night
                loss += extra_night * 24 * 0.6  # leak runs all day; part of it shows up in the daily gap
                inflow = metered + loss
            else:
                inflow = metered + loss
                if kind in ("estimated", "interpolated"):
                    flags = [kind]
            night = min(night, inflow / 24 * 0.9)
            rows.append({
                "dma_id": dma_id,
                "ts": _day_ts(d),
                "metered_consumption_kl": f"{metered:.1f}",
                "night_flow_kl_h": f"{night:.1f}",
                "inflow_kl": f"{inflow:.1f}",
                "data_quality_flags": "|".join(flags),
                "ground_truth_tag": label or "",
            })
            d += timedelta(days=1)
    return rows


def generate_history(conn, days: int = HISTORY_DAYS) -> IngestReport:
    """Build the history and insert it (validated like any other input) as source='generated'."""
    report = ingest_rows(conn, "dma_metrics", build_history(conn, days), source="generated")
    report.notes.append(f"{GENERATOR_VERSION}: {days}-day synthetic baseline per DMA, labelled source=generated")
    return report


def export_csv(rows: list[dict], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) + ["source"], lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({**r, "source": "generated"})
    return path
