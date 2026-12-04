"""Adapter between the API and the ingest / intelligence modules.

Ingest and scenario replay are Member A's `app.ingest` (one ingest path, called directly). The ranked queue
is Member B's `app.fusion.build_queue` when it is importable; otherwise, or if it raises at runtime, the API
degrades to the built-in fallback ranker (app/api/fallback_ranker.py) with review_required on every item,
and logs + counts it.
"""
from __future__ import annotations

import importlib
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from app import db as _db
from app import ingest as a_ingest
from app.api import fallback_ranker
from app.api.observability import (DEGRADED_DMAS, FUSION_FALLBACK, INGEST_ROWS, QUEUE_BUILD, QUEUE_CACHE,
                                   REVIEW_ITEMS)
from app.api.timeutil import utcnow_iso
from app.contracts import IngestReport, QueueItem, QueueResponse
from app.db import bump_data_version, data_version, get_as_of, get_state

log = logging.getLogger("pipeline")

DV_TTL_SECONDS = 0.5  # how long a worker trusts its last read of data_version (other workers may have written)


def _external(module: str, func: str) -> Optional[Callable]:
    try:
        mod = importlib.import_module(module)
    except ImportError:
        return None
    fn = getattr(mod, func, None)
    return fn if callable(fn) else None


def components() -> dict[str, str]:
    return {
        "ingest": "app.ingest",
        "scenarios": "app.ingest",
        "fusion": "app.fusion" if _external("app.fusion", "build_queue") else "builtin",
    }


def _as_reports(result: Any, kind: str) -> list[IngestReport]:
    if result is None:
        return []
    if isinstance(result, (list, tuple)):
        return [r for x in result for r in _as_reports(x, kind)]
    if isinstance(result, IngestReport):
        return [result]
    if isinstance(result, dict):
        return [IngestReport.model_validate({"kind": kind, **result})]
    return [IngestReport(kind=kind, notes=[str(result)])]


def _count(reports: list[IngestReport]) -> list[IngestReport]:
    for r in reports:
        INGEST_ROWS.labels(r.kind, "accepted").inc(r.accepted)
        INGEST_ROWS.labels(r.kind, "rejected").inc(r.rejected)
    return reports


# ---------------------------------------------------------------- ingest (Member A, called directly)
def load_baseline(conn: sqlite3.Connection, data_dir: Path) -> list[IngestReport]:
    res = a_ingest.load_baseline(conn, data_dir)
    bump_data_version(conn)
    return _count(_as_reports(res, "baseline"))


def ingest_rows(conn: sqlite3.Connection, data_dir: Path, kind: str, rows: list[dict], source: str) -> IngestReport:
    res = a_ingest.ingest_rows(conn, kind, rows, source)
    bump_data_version(conn)
    reps = _count(_as_reports(res, kind))
    return reps[0] if reps else IngestReport(kind=kind, source=source)


def replay_scenario(conn: sqlite3.Connection, data_dir: Path, scenario_id: str) -> list[IngestReport]:
    res = a_ingest.replay_scenario(conn, data_dir, scenario_id)
    bump_data_version(conn)
    return _count(_as_reports(res, f"scenario_{scenario_id}"))


# ---------------------------------------------------------------- queue
class QueueService:
    """Builds the ranked queue, caches it per data version, keeps a snapshot for read-only mode."""

    def __init__(self, snapshot_path: Path):
        self.snapshot_path = snapshot_path
        self._lock = threading.Lock()
        self._build_lock = threading.Lock()
        self._cache_key: Optional[tuple] = None
        self._cache: Optional[QueueResponse] = None
        self._cache_bytes: Optional[bytes] = None   # the same queue, already serialized to JSON
        self._dv_cache: Optional[tuple] = None      # (read at, data_version, local bump counter)
        self._snapshot: Optional[dict] = None

    def invalidate(self) -> None:
        with self._lock:
            self._cache_key, self._cache, self._cache_bytes = None, None, None
            self._dv_cache = None

    def _data_version(self, conn: sqlite3.Connection) -> int:
        """data_version with a short TTL: other worker processes change it, this process's own writers
        reset it at once (LOCAL_BUMPS), so a repeat /queue costs no database read."""
        now, local = time.monotonic(), _db.LOCAL_BUMPS[0]
        c = self._dv_cache
        if c is not None and now - c[0] < DV_TTL_SECONDS and c[2] == local:
            return c[1]
        v = data_version(conn)
        self._dv_cache = (now, v, local)
        return v

    def peek_bytes(self, disabled_roles: set[str], fusion_down: bool) -> Optional[bytes]:
        """Hot path: the serialized queue if the cache is valid, with no database and no model work; else None."""
        c = self._dv_cache
        if c is None or time.monotonic() - c[0] >= DV_TTL_SECONDS or c[2] != _db.LOCAL_BUMPS[0]:
            return None
        key = (c[1], tuple(sorted(disabled_roles)), fusion_down, components()["fusion"])
        with self._lock:
            if self._cache_key == key and self._cache_bytes is not None:
                QUEUE_CACHE.labels("hit").inc()
                return self._cache_bytes
        return None

    def get_bytes(self, conn: sqlite3.Connection, disabled_roles: set[str], fusion_down: bool) -> bytes:
        resp = self.get(conn, disabled_roles, fusion_down)
        with self._lock:
            if self._cache is resp and self._cache_bytes is not None:
                return self._cache_bytes
        return resp.model_dump_json().encode()

    def get(self, conn: sqlite3.Connection, disabled_roles: set[str], fusion_down: bool) -> QueueResponse:
        key = (self._data_version(conn), tuple(sorted(disabled_roles)), fusion_down, components()["fusion"])
        with self._lock:
            if self._cache_key == key and self._cache is not None:
                QUEUE_CACHE.labels("hit").inc()
                return self._cache
        with self._build_lock:  # one build at a time; others wait and reuse it
            with self._lock:
                if self._cache_key == key and self._cache is not None:
                    QUEUE_CACHE.labels("hit").inc()
                    return self._cache
            QUEUE_CACHE.labels("miss").inc()
            resp = self._build(conn, disabled_roles, fusion_down)
            payload = resp.model_dump_json().encode()
            with self._lock:
                self._cache_key, self._cache, self._cache_bytes = key, resp, payload
            self._save_snapshot(resp)
            return resp

    def _build(self, conn: sqlite3.Connection, disabled: set[str], fusion_down: bool) -> QueueResponse:
        as_of = get_as_of(conn)
        reasons: list[str] = []
        fusion = _external("app.fusion", "build_queue")
        t0 = time.perf_counter()
        items: list[QueueItem]
        if fusion_down:
            ranker = "fallback"
            reasons.append("Fusion layer switched off (resilience demo): fallback ranker, every item needs human review")
            FUSION_FALLBACK.labels("switched_off").inc()
            items = fallback_ranker.build_queue(conn, as_of, disabled, forced_fallback=True)
        elif fusion is not None:
            try:
                raw = fusion(conn, as_of, set(disabled))
                items = [i if isinstance(i, QueueItem) else QueueItem.model_validate(i) for i in raw]
                ranker = "fusion"
            except Exception as exc:  # degrade, never crash the operator screen
                log.exception("fusion_failed", extra={"event": "fusion_failed", "error": type(exc).__name__})
                FUSION_FALLBACK.labels("error").inc()
                ranker = "fallback"
                reasons.append(f"Fusion layer error ({type(exc).__name__}): fallback ranker, every item needs human review")
                items = fallback_ranker.build_queue(conn, as_of, disabled, forced_fallback=True)
        else:
            ranker = "builtin"
            items = fallback_ranker.build_queue(conn, as_of, disabled)
        QUEUE_BUILD.labels(ranker).observe(time.perf_counter() - t0)

        items.sort(key=lambda i: (i.rank if i.rank > 0 else 10**6, -i.priority_score))
        for n, it in enumerate(items, start=1):
            it.rank = n
        for it in items:  # fusion leaves the Bangla sample alert empty; derive it from the item's own evidence
            if not it.alert_bn:
                it.alert_bn = fallback_ranker.alert_bn_for_item(it, as_of)
        self._attach_cases(conn, items)
        self._update_rank_snapshot(conn, items, as_of)

        if (gs := get_state(conn, "global_ingest_status", "ok")) != "ok":
            reasons.append(f"Global ingest status: {gs}")
        degraded = [i for i in items if i.freshness in ("stale", "offline")]
        if degraded:
            reasons.append("Degraded feeds: " + ", ".join(f"{i.dma_id} {i.freshness}" for i in degraded))
        if disabled:
            reasons.append(f"Role(s) down: {', '.join(sorted(disabled))}")
        DEGRADED_DMAS.set(len(degraded))
        REVIEW_ITEMS.set(sum(i.review_required for i in items))
        resp = QueueResponse(as_of=as_of, generated_at=utcnow_iso(), ranker=ranker, degraded=bool(reasons),
                             degraded_reasons=reasons, disabled_roles=sorted(disabled), items=items)
        log.info("queue_built", extra={"event": "queue_built", "ranker": ranker, "as_of": as_of, "items": len(items),
                                       "review_required": sum(i.review_required for i in items),
                                       "top": items[0].dma_id if items else None})
        return resp

    @staticmethod
    def _attach_cases(conn: sqlite3.Connection, items: list[QueueItem]) -> None:
        open_cases = {}
        for c in conn.execute("SELECT case_id, dma_id, status, owner FROM cases ORDER BY created_at"):
            if c["status"] != "closed" or c["dma_id"] not in open_cases:
                open_cases[c["dma_id"]] = c
        for it in items:
            c = open_cases.get(it.dma_id)
            if c:
                it.case_id, it.case_status, it.case_owner = c["case_id"], c["status"], c["owner"]

    @staticmethod
    def _update_rank_snapshot(conn: sqlite3.Connection, items: list[QueueItem], as_of: Optional[str]) -> None:
        """Remember the last rank of each DMA while its feed is live; stale/offline DMAs keep theirs (frozen)."""
        try:
            for it in items:
                if it.freshness not in ("stale", "offline"):
                    conn.execute("INSERT INTO rank_snapshot VALUES(?,?,?,?) ON CONFLICT(dma_id) DO UPDATE SET "
                                 "priority_score=excluded.priority_score, rank=excluded.rank, as_of=excluded.as_of",
                                 (it.dma_id, it.priority_score, it.rank, as_of))
            conn.commit()
        except sqlite3.Error:
            log.warning("rank_snapshot_write_failed", extra={"event": "rank_snapshot_write_failed"})

    # -------- cached snapshot for DB problems
    def _save_snapshot(self, resp: QueueResponse) -> None:
        data = resp.model_dump(mode="json")
        with self._lock:
            self._snapshot = data
        try:
            self.snapshot_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.snapshot_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.snapshot_path)
        except OSError:
            log.warning("snapshot_write_failed", extra={"event": "snapshot_write_failed"})

    def snapshot(self, reason: str) -> Optional[QueueResponse]:
        data = self._snapshot
        if data is None and self.snapshot_path.is_file():
            data = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
        if data is None:
            return None
        resp = QueueResponse.model_validate(data)
        resp.served_from_snapshot = True
        resp.snapshot_taken_at = resp.generated_at
        resp.degraded = True
        resp.degraded_reasons = [f"{reason}: read-only cached snapshot from {resp.generated_at}; case actions disabled",
                                 *resp.degraded_reasons]
        return resp
