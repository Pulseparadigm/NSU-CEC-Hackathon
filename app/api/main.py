"""FastAPI application: API + operator UI + health/readiness/metrics."""
from __future__ import annotations

import csv
import io
import logging
import os
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Iterator, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest, multiprocess
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel

from app import APP_VERSION
from app.api import pipeline
from app.ingest.loader import PRIMARY_KEYS as KINDS
from app.ingest.scenarios import SCENARIOS
from app.ingest.db import ensure_schema
from app.api.observability import (CASE_TRANSITIONS, DB_READONLY, HTTP_LATENCY, HTTP_REQUESTS, ROLES_DOWN,
                                   SCENARIO_REPLAYS, setup_logging)
from app.api.resilience import STATE
from app.api.timeutil import utcnow_iso
from app.cases import service as cases
from app.cases.audit import audit_csv, list_audit
from app.config import PROJECT_ROOT, Settings, get_settings
from app.contracts import (MODEL_VERSION, POLICY_VERSION, ROLE_NAMES, CaseCreate, CaseTransition, IngestReport,
                           QueueResponse)
from app.db import connect, get_as_of, get_state, reset_all

log = logging.getLogger("api")
UI_DIR = PROJECT_ROOT / "app" / "ui"
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
SCENARIO_INFO = {
    "A": "Billing-cycle consumption spike (JTR-002): artifact vs physical loss",
    "B": "Report flood with flat metrics (DHN-003): dedup, verification-first",
    "C": "Stale/offline pressure feed (GUL-014 stale, MDP-007 offline): degraded mode",
    "D": "Heat demand + real leak (MDP-007): multi-cause narrative",
    "E": "Work order WO-8831 closed, metrics normalise (GUL-014): case closure + rank refresh",
}


class RowsIn(BaseModel):
    rows: list[dict[str, Any]]
    source: str = "api"


class ResilienceIn(BaseModel):
    disabled_roles: Optional[list[str]] = None
    fusion_down: Optional[bool] = None
    db_readonly: Optional[bool] = None


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level)
    queue_service = pipeline.QueueService(settings.snapshot_path)
    STATE.bind(settings.db_path)  # resilience switches are shared by every worker through the database

    def open_conn() -> sqlite3.Connection:
        conn = connect(settings.db_path)
        return conn

    def bootstrap(reset: bool = False) -> list[IngestReport]:
        conn = open_conn()
        try:
            ensure_schema(conn)
            if reset:
                reset_all(conn)
            reports: list[IngestReport] = []
            if reset or get_state(conn, "baseline_loaded") != "1":
                reports = pipeline.load_baseline(conn, settings.data_dir)
            queue_service.invalidate()
            queue_service.get(conn, STATE.disabled_roles, STATE.fusion_down)  # warm cache + live rank snapshot
            return reports
        finally:
            conn.close()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        conn = open_conn()
        ensure_schema(conn)
        conn.close()
        if settings.autoload_baseline:
            bootstrap(reset=False)
        _conn = open_conn()
        try:
            if _conn.execute("SELECT COUNT(*) FROM dma_master").fetchone()[0] and \
                    not _conn.execute("SELECT COUNT(*) FROM dma_metrics WHERE source='generated'").fetchone()[0]:
                log.warning("history_missing", extra={"event": "history_missing",
                            "hint": "database has no generated 28-day history; run Reset (POST /admin/reset)"})
        finally:
            _conn.close()
        log.info("startup", extra={"event": "startup", "version": APP_VERSION, "data_dir": settings.data_dir.name,
                                   "components": pipeline.components()})
        yield
        log.info("shutdown", extra={"event": "shutdown"})

    app = FastAPI(title="Water Loss & Leak Prioritization Command Platform", version=APP_VERSION,
                  lifespan=lifespan,
                  description="Decision support only: ranks what to investigate, never dispatches or changes billing.")
    app.state.settings = settings
    app.state.queue = queue_service

    # ------------------------------------------------------------ middleware
    @app.middleware("http")
    async def observe(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        t0 = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["x-request-id"] = rid
            return response
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", None) or ("/ui" if request.url.path.startswith("/ui") else "unmatched")
            dt = time.perf_counter() - t0
            HTTP_REQUESTS.labels(request.method, path, str(status)).inc()
            HTTP_LATENCY.labels(request.method, path).observe(dt)
            if path not in ("/metrics", "/health", "/ui"):
                log.info("request", extra={"event": "request", "request_id": rid, "method": request.method,
                                           "route": path, "status": status, "ms": round(dt * 1000, 1)})

    # ------------------------------------------------------------ dependencies
    def get_conn() -> Iterator[sqlite3.Connection]:
        conn = open_conn()
        try:
            yield conn
        finally:
            conn.close()

    def writable() -> None:
        if STATE.db_readonly:
            raise HTTPException(503, "Database in read-only degraded mode: actions are disabled until it recovers")

    @app.exception_handler(cases.CaseError)
    async def case_error(_: Request, exc: cases.CaseError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.exception_handler(ValueError)
    async def value_error(_: Request, exc: ValueError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    # ------------------------------------------------------------ ops
    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/ui/")

    @app.get("/health", tags=["ops"])
    def health():
        """Liveness: the process is up."""
        return {"status": "ok", "version": APP_VERSION, "time": utcnow_iso()}

    @app.get("/ready", tags=["ops"])
    def ready():
        """Readiness: DB reachable and baseline loaded."""
        checks: dict[str, Any] = {}
        try:
            conn = open_conn()
            try:
                checks["db"] = "ok"
                n = conn.execute("SELECT COUNT(*) FROM dma_master").fetchone()[0]
                checks["baseline_loaded"] = n > 0
                checks["dma_count"] = n
                checks["as_of"] = get_as_of(conn)
                gen = conn.execute("SELECT COUNT(*) FROM dma_metrics WHERE source='generated'").fetchone()[0]
                checks["history_rows_generated"] = gen
                if n > 0 and gen == 0:
                    checks["warning"] = ("no 28-day history in this database (created before the history generator): "
                                         "baselines are too short. Use Reset (POST /admin/reset or `python run.py --reset`).")
                checks["global_ingest_status"] = get_state(conn, "global_ingest_status", "unknown")
            finally:
                conn.close()
        except sqlite3.Error as exc:
            checks["db"] = f"error: {type(exc).__name__}"
        checks["db_readonly_mode"] = STATE.db_readonly
        checks["components"] = pipeline.components()
        ok = checks.get("db") == "ok" and checks.get("baseline_loaded")
        return JSONResponse(status_code=200 if ok else 503, content={"status": "ready" if ok else "not_ready", **checks})

    @app.get("/metrics", tags=["ops"], include_in_schema=False)
    def metrics():
        ROLES_DOWN.set(len(STATE.disabled_roles))
        DB_READONLY.set(int(STATE.db_readonly))
        if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):  # several workers: merge every worker's counters
            registry = CollectorRegistry()
            multiprocess.MultiProcessCollector(registry)
            return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/version", tags=["ops"])
    def version():
        return {"app_version": APP_VERSION, "policy_version": POLICY_VERSION, "model_version": MODEL_VERSION,
                "components": pipeline.components()}

    # ------------------------------------------------------------ queue + DMA
    def _queue_sync(role_off: list[str]) -> QueueResponse:
        bad = set(role_off) - set(ROLE_NAMES)
        if bad:
            raise HTTPException(422, f"unknown role(s) {sorted(bad)}")
        disabled = STATE.disabled_roles | set(role_off)
        if STATE.db_readonly:
            snap = queue_service.snapshot("Database unavailable (simulated)")
            if snap is None:
                raise HTTPException(503, "Database unavailable and no cached snapshot yet")
            return snap
        try:
            conn = open_conn()
            try:
                return queue_service.get(conn, disabled, STATE.fusion_down)
            finally:
                conn.close()
        except sqlite3.Error as exc:
            log.error("queue_db_error", extra={"event": "queue_db_error", "error": type(exc).__name__})
            snap = queue_service.snapshot(f"Database error ({type(exc).__name__})")
            if snap is None:
                raise HTTPException(503, "Database error and no cached snapshot available")
            return snap

    @app.get("/queue", response_model=QueueResponse, tags=["queue"])
    async def get_queue(role_off: list[str] = Query(default=[], description="Extra roles to switch off for this request")):
        # Hot path: a valid cached queue is returned as ready-made JSON, with no thread hop, database read or
        # validation. Anything else (cache miss, role_off, read-only mode, errors) takes the full path.
        if not role_off and not STATE.db_readonly:
            fast = queue_service.peek_bytes(STATE.disabled_roles, STATE.fusion_down)
            if fast is not None:
                return Response(fast, media_type="application/json")
        return await run_in_threadpool(_queue_sync, role_off)

    def _queue_item(dma_id: str) -> Optional[dict]:
        q = _queue_sync([])
        for it in q.items:
            if it.dma_id == dma_id:
                return it.model_dump(mode="json")
        return None

    @app.get("/dma", tags=["queue"])
    def list_dmas(conn: sqlite3.Connection = Depends(get_conn)):
        out = []
        bounds = {r["dma_id"]: r["geojson"] for r in conn.execute("SELECT * FROM dma_boundaries")}
        for d in conn.execute("SELECT * FROM dma_master ORDER BY dma_id"):
            row = dict(d)
            row["has_polygon"] = d["dma_id"] in bounds
            row["geometry"] = bounds.get(d["dma_id"])
            out.append(row)
        sites = [dict(s) for s in conn.execute("SELECT * FROM critical_sites")]
        return {"dmas": out, "critical_sites": sites}

    @app.get("/dma/{dma_id}", tags=["queue"])
    def dma_detail(dma_id: str, conn: sqlite3.Connection = Depends(get_conn)):
        d = conn.execute("SELECT * FROM dma_master WHERE dma_id=?", (dma_id,)).fetchone()
        if d is None:
            raise HTTPException(404, f"unknown DMA {dma_id}")
        q = lambda sql: [dict(r) for r in conn.execute(sql, (dma_id,))]  # noqa: E731
        metrics = q("SELECT ts, observed_at, metered_consumption_kl, night_flow_kl_h, inflow_kl, data_quality_flags,"
                    " source FROM dma_metrics WHERE dma_id=? AND source!='invalid_ingest' ORDER BY ts, id")
        for m in metrics:  # ground_truth_tag deliberately not exposed
            m["apparent_loss_kl"] = None if m["inflow_kl"] is None else round(m["inflow_kl"] - m["metered_consumption_kl"], 1)
        return {
            "dma": dict(d),
            "queue_item": _queue_item(dma_id),
            "metrics": metrics,
            "reports": q("SELECT report_id, ts, channel, text, language, landmark, dma_id_hint, duplicate_of,"
                         " review_flag, source FROM reports WHERE resolved_dma_id=? ORDER BY ts DESC"),
            "work_orders": q("SELECT * FROM work_orders WHERE dma_id=? ORDER BY opened_at DESC"),
            "pressure_events": q("SELECT * FROM pressure_events WHERE dma_id=? ORDER BY ts_start DESC"),
            "sensors": q("SELECT * FROM sensor_status WHERE dma_id=?"),
            "critical_sites": q("SELECT * FROM critical_sites WHERE dma_id=?"),
            "cases": cases.list_cases(conn, dma_id=dma_id),
        }

    @app.get("/crews", tags=["queue"])
    def list_crews(conn: sqlite3.Connection = Depends(get_conn)):
        return [dict(r) for r in conn.execute("SELECT * FROM crews ORDER BY crew_id")]

    @app.get("/work_orders", tags=["queue"])
    def list_work_orders(conn: sqlite3.Connection = Depends(get_conn)):
        return [dict(r) for r in conn.execute("SELECT * FROM work_orders ORDER BY opened_at DESC")]

    @app.get("/reports/review", tags=["queue"])
    def reports_needing_review(conn: sqlite3.Connection = Depends(get_conn)):
        """Reports that could not be mapped to a DMA (ambiguous landmark): a human decides."""
        return [dict(r) for r in conn.execute(
            "SELECT report_id, ts, channel, text, landmark, dma_id_hint FROM reports WHERE resolved_dma_id IS NULL")]

    # ------------------------------------------------------------ ingest + scenarios
    @app.post("/ingest/baseline", tags=["ingest"], dependencies=[Depends(writable)])
    def ingest_baseline(reset: bool = True):
        """(Re)load Data_Pack/samples. reset=true wipes the DB first (clean demo baseline)."""
        reps = bootstrap(reset=reset)
        return {"reports": [r.model_dump() for r in reps], "as_of": _as_of()}

    @app.post("/admin/reset", tags=["ingest"], dependencies=[Depends(writable)])
    def admin_reset():
        reps = bootstrap(reset=True)
        return {"status": "reset", "reports": [r.model_dump() for r in reps], "as_of": _as_of()}

    def _as_of() -> Optional[str]:
        conn = open_conn()
        try:
            return get_as_of(conn)
        finally:
            conn.close()

    @app.post("/ingest/{kind}", tags=["ingest"], dependencies=[Depends(writable)])
    async def ingest(kind: str, request: Request, source: str = Query(default="api", max_length=40)):
        """Ingest rows of one source type: multipart CSV upload (`file`) or JSON body `{"rows": [...]}`.
        Every row is schema-validated; invalid rows are rejected and logged in /ingest/rejects."""
        if kind not in KINDS:
            raise HTTPException(404, f"unknown kind {kind!r}; expected one of {sorted(KINDS)}")
        ctype = request.headers.get("content-type", "")
        file = None
        if ctype.startswith("multipart/form-data"):
            form = await request.form()
            file = form.get("file")
            if not hasattr(file, "read"):
                raise HTTPException(422, 'multipart upload needs a "file" field (CSV)')
        if file is not None:
            raw = await file.read(MAX_UPLOAD_BYTES + 1)
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, "file too large (max 5 MB)")
            try:
                rows = [dict(r) for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))]
            except UnicodeDecodeError:
                raise HTTPException(400, "CSV must be UTF-8")
        else:
            try:
                body = RowsIn.model_validate(await request.json())
            except Exception:
                raise HTTPException(422, 'expected multipart "file" (CSV) or JSON {"rows": [...]}')
            rows, source = body.rows, body.source or source
        if len(rows) > 50_000:
            raise HTTPException(413, "too many rows in one request (max 50000)")
        conn = open_conn()
        try:
            rep = pipeline.ingest_rows(conn, settings.data_dir, kind, rows, source)
        finally:
            conn.close()
        queue_service.invalidate()
        return rep.model_dump()

    @app.get("/ingest/rejects", tags=["ingest"])
    def ingest_rejects(conn: sqlite3.Connection = Depends(get_conn), limit: int = Query(200, ge=1, le=5000)):
        import json as _json
        rows = []
        for r in conn.execute("SELECT * FROM ingest_rejects ORDER BY id DESC LIMIT ?", (limit,)):
            d = dict(r)
            d["raw"] = _json.loads(d["raw"] or "{}")
            rows.append(d)
        return rows

    @app.get("/scenarios", tags=["scenarios"])
    def list_scenarios(conn: sqlite3.Connection = Depends(get_conn)):
        replayed = {r["entity_id"]: r["ts"] for r in conn.execute(
            "SELECT entity_id, MAX(ts) AS ts FROM audit_log WHERE entity_type='scenario' GROUP BY entity_id")}
        return [{"id": k, "folder": v["folder"], "description": SCENARIO_INFO[k], "replayed_at": replayed.get(k)}
                for k, v in SCENARIOS.items()]

    @app.post("/scenarios/{scenario_id}/replay", tags=["scenarios"], dependencies=[Depends(writable)])
    def replay(scenario_id: str):
        sid = scenario_id.upper()
        if sid not in SCENARIOS:
            raise HTTPException(404, f"unknown scenario {scenario_id!r}; expected A-E")
        conn = open_conn()
        try:
            queue_service.get(conn, STATE.disabled_roles, STATE.fusion_down)  # capture live ranks before replay
            reps = pipeline.replay_scenario(conn, settings.data_dir, sid)
            queue_service.invalidate()
            q = queue_service.get(conn, STATE.disabled_roles, STATE.fusion_down)
        finally:
            conn.close()
        SCENARIO_REPLAYS.labels(sid).inc()
        log.info("scenario_replayed", extra={"event": "scenario_replayed", "scenario": sid, "as_of": q.as_of})
        return {"scenario": sid, "description": SCENARIO_INFO[sid], "as_of": q.as_of,
                "reports": [r.model_dump() for r in reps],
                "top": [{"rank": i.rank, "dma_id": i.dma_id, "pattern": i.pattern, "confidence": i.confidence,
                         "review_required": i.review_required} for i in q.items[:5]]}

    # ------------------------------------------------------------ resilience
    @app.get("/admin/resilience", tags=["resilience"])
    def get_resilience():
        return STATE.as_dict()

    @app.post("/admin/resilience", tags=["resilience"])
    def set_resilience(body: ResilienceIn):
        if body.db_readonly is True and not STATE.db_readonly:
            # make sure there is a snapshot to fall back on
            conn = open_conn()
            try:
                queue_service.get(conn, STATE.disabled_roles, STATE.fusion_down)
            finally:
                conn.close()
        STATE.update(disabled_roles=body.disabled_roles, fusion_down=body.fusion_down, db_readonly=body.db_readonly)
        log.warning("resilience_changed", extra={"event": "resilience_changed", **STATE.as_dict()})
        return STATE.as_dict()

    # ------------------------------------------------------------ cases + audit
    @app.get("/cases", tags=["cases"])
    def get_cases(status: Optional[str] = None, dma_id: Optional[str] = None,
                  conn: sqlite3.Connection = Depends(get_conn)):
        return cases.list_cases(conn, status=status, dma_id=dma_id)

    @app.post("/cases", tags=["cases"], status_code=201, dependencies=[Depends(writable)])
    def post_case(req: CaseCreate, conn: sqlite3.Connection = Depends(get_conn)):
        item = _queue_item(req.dma_id)
        snap = None
        if item:
            snap = {k: item[k] for k in ("rank", "priority_score", "pattern", "confidence", "confidence_band",
                                         "review_required", "freshness", "next_step")}
            snap["as_of"] = get_as_of(conn)
            # what every role said at alert time, so a later outcome can be compared with it
            snap["role_scores"] = {r["role"]: {"score": r["score"], "confidence": r["confidence"],
                                               "freshness": r["freshness"], "status": r["status"]}
                                   for r in item.get("role_outputs", [])}
            snap["factors"] = {f["name"]: f["contribution"] for f in item.get("factors", [])}
            snap["policy_version"] = POLICY_VERSION
            snap["model_version"] = MODEL_VERSION
        case = cases.create_case(conn, req, snapshot=snap)
        queue_service.invalidate()
        CASE_TRANSITIONS.labels("create").inc()
        log.info("case_created", extra={"event": "case_created", "case_id": case["case_id"], "dma_id": req.dma_id,
                                        "actor": req.actor, "owner": req.owner})
        return case

    @app.get("/cases/{case_id}", tags=["cases"])
    def get_case(case_id: str, conn: sqlite3.Connection = Depends(get_conn)):
        case = cases.get_case(conn, case_id)
        case["audit"] = list(reversed(list_audit(conn, "case", case_id)))
        return case

    @app.post("/cases/{case_id}/transition", tags=["cases"], dependencies=[Depends(writable)])
    def post_transition(case_id: str, req: CaseTransition, conn: sqlite3.Connection = Depends(get_conn)):
        case = cases.transition(conn, case_id, req)
        queue_service.invalidate()
        CASE_TRANSITIONS.labels(req.action).inc()
        log.info("case_transition", extra={"event": "case_transition", "case_id": case_id, "action": req.action,
                                           "actor": req.actor, "to_status": case["status"]})
        return case

    @app.get("/audit", tags=["cases"])
    def get_audit(entity_type: Optional[str] = None, entity_id: Optional[str] = None,
                  format: str = Query("json", pattern="^(json|csv)$"), limit: int = Query(500, ge=1, le=5000),
                  conn: sqlite3.Connection = Depends(get_conn)):
        rows = list_audit(conn, entity_type, entity_id, limit)
        if format == "csv":
            return PlainTextResponse(audit_csv(rows), media_type="text/csv; charset=utf-8",
                                     headers={"Content-Disposition": 'attachment; filename="audit_log.csv"'})
        return rows

    @app.get("/outcomes", tags=["cases"])
    def get_outcomes(format: str = Query("json", pattern="^(json|csv)$"),
                     conn: sqlite3.Connection = Depends(get_conn)):
        """Resolved cases as labelled rows: the role scores at alert time + the confirmed field outcome."""
        rows = cases.outcome_rows(conn)
        if format == "csv":
            return PlainTextResponse(cases.outcomes_csv(rows), media_type="text/csv; charset=utf-8",
                                     headers={"Content-Disposition": 'attachment; filename="case_outcomes.csv"'})
        return rows

    if UI_DIR.is_dir():
        app.mount("/ui", StaticFiles(directory=str(UI_DIR), html=True), name="ui")
    return app


app = create_app()
