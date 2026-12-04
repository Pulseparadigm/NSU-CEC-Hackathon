import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("COMPLAINT_MODEL", "off")   # tests do not depend on whether the MuRIL weights exist on this machine

from app.api.resilience import STATE  # noqa: E402
from app.config import Settings  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    from app.api.main import create_app
    STATE.update(disabled_roles=[], fusion_down=False, db_readonly=False)
    settings = Settings(data_dir=ROOT / "Data_Pack", db_path=tmp_path / "test.db",
                        snapshot_path=tmp_path / "snap.json", host="127.0.0.1", port=0,
                        log_level="WARNING", autoload_baseline=True)
    with TestClient(create_app(settings)) as c:
        yield c
    STATE.update(disabled_roles=[], fusion_down=False, db_readonly=False)


def item(queue: dict, dma_id: str) -> dict:
    return next(i for i in queue["items"] if i["dma_id"] == dma_id)
