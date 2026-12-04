"""Where the input data and the SQLite file live.

Both are overridable with env vars so Docker and `python run.py` share one code path:
  DATA_DIR  - folder that holds `samples/`, `scenarios/`, `schemas/` (default: <repo>/Data_Pack)
  DB_PATH   - SQLite file (default: <repo>/data/neurahack.db)
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    return Path(os.environ.get("DATA_DIR") or ROOT / "Data_Pack")


def db_path() -> Path:
    return Path(os.environ.get("DB_PATH") or ROOT / "data" / "neurahack.db")


def schemas_dir() -> Path:
    return data_dir() / "schemas"


def samples_dir() -> Path:
    return data_dir() / "samples"


def scenarios_dir() -> Path:
    return data_dir() / "scenarios"
