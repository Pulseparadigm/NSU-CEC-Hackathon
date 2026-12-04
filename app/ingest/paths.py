"""Where the input data and the SQLite file live.

Defaults come from the app settings (`app.config.get_settings()`: env vars DATA_DIR, DB_PATH,
relative to the project root), so the API, Docker, `python run.py` and the ingest CLI all use
the same files. `use_data_dir()` lets a caller (the API passes `data_dir` explicitly) override it.
"""
from __future__ import annotations

from pathlib import Path

from app.config import PROJECT_ROOT, get_settings

ROOT = PROJECT_ROOT
_override: Path | None = None


def use_data_dir(path: str | Path | None) -> None:
    global _override
    _override = Path(path) if path is not None else None


def data_dir() -> Path:
    return _override or get_settings().data_dir


def db_path() -> Path:
    return get_settings().db_path


def schemas_dir() -> Path:
    return data_dir() / "schemas"


def samples_dir() -> Path:
    return data_dir() / "samples"


def scenarios_dir() -> Path:
    return data_dir() / "scenarios"
