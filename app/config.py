"""Runtime configuration from environment variables (and an optional `.env` file).

Same code runs in Docker and with `python run.py`; only env vars differ.
All paths default to locations relative to the project root, so nothing is OS-specific.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader: KEY=VALUE lines, no override of variables already set."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _path(env: str, default: Path) -> Path:
    raw = os.environ.get(env)
    if not raw:
        return default
    p = Path(raw)
    return p if p.is_absolute() else (PROJECT_ROOT / p)


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    snapshot_path: Path
    host: str
    port: int
    log_level: str
    autoload_baseline: bool


def get_settings() -> Settings:
    _load_dotenv(PROJECT_ROOT / ".env")
    db_path = _path("DB_PATH", PROJECT_ROOT / "data" / "platform.db")
    return Settings(
        data_dir=_path("DATA_DIR", PROJECT_ROOT / "Data_Pack"),
        db_path=db_path,
        snapshot_path=_path("SNAPSHOT_PATH", db_path.parent / "queue_snapshot.json"),
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        autoload_baseline=os.environ.get("AUTOLOAD_BASELINE", "1") not in ("0", "false", "False"),
    )
