"""UTC timestamp helpers (Data_Pack uses ISO-8601 with a trailing Z)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional


def parse_ts(value: Optional[str]) -> Optional[datetime]:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None  # Data_Pack timestamps are always explicit UTC
    return dt.astimezone(timezone.utc)


def iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utcnow_iso() -> str:
    return iso(datetime.now(timezone.utc))  # type: ignore[return-value]


def hours_between(later: Optional[str], earlier: Optional[str]) -> Optional[float]:
    a, b = parse_ts(later), parse_ts(earlier)
    if a is None or b is None:
        return None
    return (a - b).total_seconds() / 3600.0
