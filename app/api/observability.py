"""Structured JSON logging with PII redaction + Prometheus metrics."""
from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any

from prometheus_client import Counter, Gauge, Histogram

# ---------------------------------------------------------------- PII redaction
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Bangladeshi mobiles (01XXXXXXXXX, +8801XXXXXXXXX) and other +country numbers; not dates/ids
_PHONE = re.compile(r"(?<![\d-])(?:\+?880[\s-]?|0)1[3-9]\d{2}[\s-]?\d{6}(?!\d)|\+\d{1,3}[\s-]?\d{6,12}(?!\d)")
_TOKEN = re.compile(r"(?i)\b(bearer|token|api[_-]?key|password|secret)\b(\s*[:=]\s*|\s+)\S+")
# fields whose values may carry citizen PII: never logged verbatim
SENSITIVE_KEYS = {"text", "phone", "email", "name", "reporter", "address", "lat", "lon", "raw", "password", "token"}


def redact(value: Any) -> Any:
    if isinstance(value, str):
        value = _EMAIL.sub("[email]", value)
        value = _TOKEN.sub(lambda m: f"{m.group(1)}=[redacted]", value)
        return _PHONE.sub("[phone]", value)
    if isinstance(value, dict):
        return {k: ("[redacted]" if str(k).lower() in SENSITIVE_KEYS else redact(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


_STD = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in _STD and not k.startswith("_"):
                out[k] = v
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(redact(out), ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers[:] = []
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # replaced by our request log


# ---------------------------------------------------------------- metrics
HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("http_request_duration_seconds", "HTTP request latency", ["method", "route"],
                         buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))
INGEST_ROWS = Counter("ingest_rows_total", "Ingested rows", ["kind", "result"])
QUEUE_BUILD = Histogram("queue_build_seconds", "Time to build the ranked queue", ["ranker"])
QUEUE_CACHE = Counter("queue_cache_total", "Queue cache lookups", ["result"])
FUSION_FALLBACK = Counter("fusion_fallback_total", "Times the fallback ranker was used", ["reason"])
CASE_TRANSITIONS = Counter("case_transitions_total", "Case workflow transitions", ["action"])
SCENARIO_REPLAYS = Counter("scenario_replays_total", "Scenario replays", ["scenario"])
DEGRADED_DMAS = Gauge("degraded_dmas", "DMAs with stale/offline feeds in the last queue", multiprocess_mode="livemostrecent")
REVIEW_ITEMS = Gauge("review_required_items", "Queue items flagged review_required in the last queue", multiprocess_mode="livemostrecent")
ROLES_DOWN = Gauge("roles_down", "Intelligence roles currently switched off", multiprocess_mode="livemostrecent")
DB_READONLY = Gauge("db_readonly_mode", "1 when the API serves a cached read-only snapshot", multiprocess_mode="livemostrecent")
