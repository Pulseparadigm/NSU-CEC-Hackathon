"""Resilience switches for the live demo (in-memory, per process).

- disabled_roles: one or more intelligence roles 'down' -> fusion uses the rest and shows the gap
- fusion_down:    model/fusion service unavailable -> fallback ranker + review_required everywhere
- db_readonly:    DB issue -> queue served from the last cached snapshot, all writes refused (503)
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field

from app.contracts import ROLE_NAMES


@dataclass
class ResilienceState:
    disabled_roles: set[str] = field(default_factory=set)
    fusion_down: bool = False
    db_readonly: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def update(self, *, disabled_roles=None, fusion_down=None, db_readonly=None) -> None:
        with self._lock:
            if disabled_roles is not None:
                bad = set(disabled_roles) - set(ROLE_NAMES)
                if bad:
                    raise ValueError(f"unknown role(s): {sorted(bad)}; expected {list(ROLE_NAMES)}")
                self.disabled_roles = set(disabled_roles)
            if fusion_down is not None:
                self.fusion_down = bool(fusion_down)
            if db_readonly is not None:
                self.db_readonly = bool(db_readonly)

    def as_dict(self) -> dict:
        return {"disabled_roles": sorted(self.disabled_roles), "fusion_down": self.fusion_down,
                "db_readonly": self.db_readonly, "roles": list(ROLE_NAMES)}


STATE = ResilienceState()
