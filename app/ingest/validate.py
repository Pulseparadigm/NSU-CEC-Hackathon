"""Row validation against the Data_Pack JSON schemas.

CSV values arrive as strings, so each row is first coerced to the types its schema
declares (numbers, integers, UTC timestamps, pipe-separated flag arrays, empty or
literal "null" -> missing), then checked with jsonschema (required, enum, minimum,
pattern), then checked against the known DMA list. A row either comes back clean
or with a list of human-readable reasons; nothing is silently fixed or dropped.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from jsonschema import Draft202012Validator

from . import paths

# Data kind -> schema file name (without .schema.json). Kinds match SQLite table names.
KINDS = (
    "dma_master",
    "dma_metrics",
    "citizen_reports",
    "work_orders",
    "pressure_events",
    "critical_sites",
    "crews",
    "landmark_gazetteer",
    "work_order_update",
    "pressure_feed_status",
)

# Fields that must name a DMA from dma_master (an unknown DMA is a reject reason).
DMA_REF_FIELDS = {
    "dma_metrics": "dma_id",
    "work_orders": "dma_id",
    "pressure_events": "dma_id",
    "critical_sites": "dma_id",
    "landmark_gazetteer": "dma_id",
}

_NULL_TOKENS = {"", "null"}


def format_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(value: str) -> datetime:
    """Parse an ISO-8601 timestamp that carries a timezone; return it in UTC."""
    dt = datetime.fromisoformat(value.strip().replace("z", "Z"))
    if dt.tzinfo is None:
        raise ValueError("timestamp has no timezone (expected UTC, e.g. 2025-12-01T00:00:00Z)")
    return dt.astimezone(timezone.utc)


def load_schema(kind: str) -> dict:
    return _load_schema(str(paths.schemas_dir()), kind)


@lru_cache(maxsize=None)
def _load_schema(folder: str, kind: str) -> dict:
    with (Path(folder) / f"{kind}.schema.json").open(encoding="utf-8") as fh:
        return json.load(fh)


def _validator(kind: str) -> Draft202012Validator:
    return _cached_validator(str(paths.schemas_dir()), kind)


@lru_cache(maxsize=None)
def _cached_validator(folder: str, kind: str) -> Draft202012Validator:
    return Draft202012Validator(_load_schema(folder, kind))


def _types(prop: dict) -> list[str]:
    t = prop.get("type")
    if t is None:  # enum-only properties hold strings in this data pack
        return ["string"]
    return [t] if isinstance(t, str) else list(t)


class _Missing:
    pass


MISSING = _Missing()


def _coerce(name: str, raw: Any, prop: dict) -> Any:
    """Coerce one raw value. Returns MISSING for empty input; raises ValueError on bad input."""
    if raw is None or (isinstance(raw, str) and raw.strip().lower() in _NULL_TOKENS):
        return MISSING
    types = _types(prop)
    if "array" in types:
        if isinstance(raw, str):
            return [tok.strip() for tok in raw.split("|") if tok.strip()]
        return list(raw)
    if "integer" in types:
        try:
            num = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{raw!r} is not of type 'integer'") from None
        if not num.is_integer():
            raise ValueError(f"{raw!r} is not of type 'integer'")
        return int(num)
    if "number" in types:
        if isinstance(raw, bool):
            raise ValueError(f"{raw!r} is not of type 'number'")
        try:
            num = float(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{raw!r} is not of type 'number'") from None
        if math.isnan(num) or math.isinf(num):
            raise ValueError(f"{raw!r} is not a finite number")
        return num
    value = str(raw).strip()
    if prop.get("format") == "date-time":
        try:
            return format_ts(parse_ts(value))
        except ValueError:
            raise ValueError(f"invalid UTC timestamp {value!r}") from None
    return value


def validate_row(
    kind: str, raw: dict[str, Any], known_dmas: Iterable[str] | None = None
) -> tuple[dict[str, Any] | None, list[str]]:
    """Return (clean_row, []) when the row is valid, else (None, reasons)."""
    schema = load_schema(kind)
    props: dict = schema.get("properties", {})
    clean: dict[str, Any] = {}
    reasons: list[str] = []

    for name, value in raw.items():
        if name is None:  # extra unnamed CSV columns
            reasons.append(f"row has more columns than the header ({value!r})")
            continue
        prop = props.get(name)
        if prop is None:
            continue  # columns outside the schema (e.g. notes) are kept out of the clean row
        try:
            coerced = _coerce(name, value, prop)
        except ValueError as exc:
            reasons.append(f"{name}: {exc}")
            continue
        if coerced is MISSING:
            if "null" in _types(prop):
                clean[name] = None
            continue
        clean[name] = coerced

    # Schema errors for fields that failed coercion are already reported above.
    failed = {r.split(":", 1)[0] for r in reasons}
    for err in sorted(_validator(kind).iter_errors(clean), key=lambda e: list(e.path)):
        field = ".".join(str(p) for p in err.path) or "row"
        if field.split(".")[0] in failed:
            continue
        if err.validator == "required":
            missing = err.message.split("'")[1] if "'" in err.message else err.message
            if missing not in failed:
                reasons.append(f"{missing}: '{missing}' is a required property (empty or missing)")
        elif err.validator == "enum":
            reasons.append(f"{field}: {err.instance!r} is not one of {err.validator_value}")
        else:
            reasons.append(f"{field}: {err.message}")

    ref = DMA_REF_FIELDS.get(kind)
    if known_dmas is not None and ref and clean.get(ref) and clean[ref] not in set(known_dmas):
        reasons.append(f"{ref}: unknown DMA {clean[ref]!r} (not in dma_master)")

    return (None, reasons) if reasons else (clean, [])
