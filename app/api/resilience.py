"""Resilience switches for the live demo, shared by all server worker processes.

- disabled_roles: one or more intelligence roles 'down' -> fusion uses the rest and shows the gap
- fusion_down:    model/fusion service unavailable -> fallback ranker + review_required everywhere
- db_readonly:    DB issue -> queue served from the last cached snapshot, all writes refused (503)

The values live in the `app_state` table (keys `res.*`) so every worker sees the same switches. Each worker
re-reads them at most once per TTL (1 s), so a change reaches all workers within about a second. Before
`bind()` is called (unit tests, scripts) the state is plain in-memory.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from app.contracts import ROLE_NAMES

TTL_SECONDS = 1.0
K_ROLES, K_FUSION, K_RO = "res.disabled_roles", "res.fusion_down", "res.db_readonly"


class ResilienceState:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._path: Optional[Path] = None
        self._disabled: set[str] = set()
        self._fusion_down = False
        self._db_readonly = False
        self._read_at = 0.0

    # ---- binding / persistence
    def bind(self, path: Path) -> None:
        """Share state through the SQLite file at `path` (starts from whatever is stored there)."""
        with self._lock:
            self._path = Path(path)
            self._disabled, self._fusion_down, self._db_readonly = set(), False, False
            self._read_at = 0.0

    def clear_stored(self) -> None:
        """Forget stored switches (called once at server start so a restart begins in normal mode)."""
        if self._path is None:
            return
        try:
            conn = sqlite3.connect(str(self._path), timeout=5)
            try:
                conn.execute("DELETE FROM app_state WHERE key LIKE 'res.%'")
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error:
            pass
        with self._lock:
            self._disabled, self._fusion_down, self._db_readonly = set(), False, False
            self._read_at = 0.0

    def _refresh(self, force: bool = False) -> None:
        if self._path is None:
            return
        now = time.monotonic()
        if not force and now - self._read_at < TTL_SECONDS:
            return
        try:
            conn = sqlite3.connect(str(self._path), timeout=2)
            try:
                rows = dict(conn.execute("SELECT key, value FROM app_state WHERE key LIKE 'res.%'").fetchall())
            finally:
                conn.close()
        except sqlite3.Error:  # table not created yet or DB busy: keep the last known values
            self._read_at = now
            return
        with self._lock:
            self._disabled = {r for r in (rows.get(K_ROLES) or "").split(",") if r}
            self._fusion_down = rows.get(K_FUSION) == "1"
            self._db_readonly = rows.get(K_RO) == "1"
            self._read_at = now

    # ---- reads
    @property
    def disabled_roles(self) -> set[str]:
        self._refresh()
        return set(self._disabled)

    @property
    def fusion_down(self) -> bool:
        self._refresh()
        return self._fusion_down

    @property
    def db_readonly(self) -> bool:
        self._refresh()
        return self._db_readonly

    # ---- writes
    def update(self, *, disabled_roles=None, fusion_down=None, db_readonly=None) -> None:
        with self._lock:
            self._refresh(force=True)
            if disabled_roles is not None:
                bad = set(disabled_roles) - set(ROLE_NAMES)
                if bad:
                    raise ValueError(f"unknown role(s): {sorted(bad)}; expected {list(ROLE_NAMES)}")
                self._disabled = set(disabled_roles)
            if fusion_down is not None:
                self._fusion_down = bool(fusion_down)
            if db_readonly is not None:
                self._db_readonly = bool(db_readonly)
            self._persist()
            self._read_at = time.monotonic()

    def _persist(self) -> None:
        if self._path is None:
            return
        try:
            conn = sqlite3.connect(str(self._path), timeout=5)
            try:
                for k, v in ((K_ROLES, ",".join(sorted(self._disabled))), (K_FUSION, "1" if self._fusion_down else "0"),
                             (K_RO, "1" if self._db_readonly else "0")):
                    conn.execute("INSERT INTO app_state(key, value) VALUES(?, ?) "
                                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error:  # DB not ready: keep it in this process only
            pass

    def as_dict(self) -> dict:
        self._refresh()
        return {"disabled_roles": sorted(self._disabled), "fusion_down": self._fusion_down,
                "db_readonly": self._db_readonly, "roles": list(ROLE_NAMES)}


STATE = ResilienceState()
