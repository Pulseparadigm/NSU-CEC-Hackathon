"""Adapter tests: the API's database layout in, QueueItem dicts out."""
import json
import re
import sqlite3
from functools import lru_cache

import pytest
from pydantic import BaseModel, Field
from typing import Any, Literal, Optional

from app.fusion import adapter, build_queue
from app.ingest import connect, rebuild

try:                                             # after the API branch is merged
    from app.db import SCHEMA as C_SCHEMA        # type: ignore
except Exception:                                # before: tested copy of its schema
    from c_schema_copy import C_SCHEMA

try:
    from app.contracts import QueueItem as ContractItem   # type: ignore
except Exception:                                # same fields as app/contracts.py on the API branch
    class _Ev(BaseModel):
        label: str
        value: Any = None
        unit: Optional[str] = None
        source: Optional[str] = None
        note: Optional[str] = None

    class _Role(BaseModel):
        dma_id: str
        role: str
        score: float = Field(ge=0, le=1)
        evidence: list[_Ev] = []
        freshness: Literal["live", "stale", "offline", "unknown"] = "unknown"
        confidence: float = Field(ge=0, le=1)
        as_of: Optional[str] = None
        pattern: Optional[str] = None
        status: Literal["ok", "down", "no_data"] = "ok"

    class _Factor(BaseModel):
        name: str
        contribution: float
        weight: float
        raw: Optional[float] = None
        detail: Optional[str] = None

    class ContractItem(BaseModel):
        rank: int = 0
        dma_id: str
        dma_name: str = ""
        priority_score: float = Field(ge=0, le=1)
        pattern: str
        pattern_label: str = ""
        confidence: float = Field(ge=0, le=1)
        confidence_band: Literal["low", "medium", "high"] = "low"
        review_required: bool = True
        freshness: Literal["live", "stale", "offline", "unknown"] = "unknown"
        rank_frozen_at: Optional[str] = None
        factors: list[_Factor] = []
        evidence: list[_Ev] = []
        role_outputs: list[_Role] = []
        next_step: str = ""
        recommended_crew: Optional[str] = None
        caveats: list[str] = []
        alternatives: list[str] = []
        human_decisions: list[str] = []
        explanation_en: str = ""
        alert_bn: Optional[str] = None

PATTERNS = {"suspected_physical_loss", "billing_artifact", "report_cluster_unverified", "demand_surge",
            "multi_cause", "pressure_stress", "normal", "insufficient_data"}
GUL, DHN, MDP7, JTR = "DMA-GUL-014", "DMA-DHN-003", "DMA-MDP-007", "DMA-JTR-002"


# ---------------------------------------------------------------- build the same data in the API's layout
def _insert(dst, table, cols, rows):
    dst.executemany(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", rows)


def to_api_layout(a: sqlite3.Connection) -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(C_SCHEMA)

    def copy(src, dst, cols, src_cols=None, extra=None):
        sc = src_cols or cols
        rows = [tuple(r[x] for x in sc) for r in a.execute(f"SELECT * FROM {src}")]
        _insert(c, dst, cols, rows)

    copy("dma_master", "dma_master", ["dma_id", "name", "zone_code", "centroid_lat", "centroid_lon", "population_est",
                                       "pipe_km_est", "parent_dma_id"])
    _insert(c, "dma_boundaries", ["dma_id", "geojson"],
            [(r[0], r[1]) for r in a.execute("SELECT dma_id, geojson FROM dma_boundaries")])
    copy("dma_metrics", "dma_metrics", ["dma_id", "ts", "metered_consumption_kl", "night_flow_kl_h", "inflow_kl",
                                         "data_quality_flags", "source", "observed_at"])
    copy("citizen_reports", "reports", ["report_id", "ts", "channel", "text", "language", "landmark", "dma_id_hint",
                                         "lat", "lon", "duplicate_of", "source"])
    copy("work_orders", "work_orders", ["wo_id", "dma_id", "opened_at", "type", "status", "priority_hint",
                                         "sla_hours_remaining", "assignee_role", "closed_at", "resolution_code", "notes"])
    copy("pressure_events", "pressure_events", ["event_id", "dma_id", "ts_start", "ts_end", "severity", "pressure_kpa",
                                                 "sensor_id", "feed_status"])
    copy("sensor_status", "sensor_status", ["sensor_id", "dma_id", "feed_status", "last_live_at", "updated_as_of"],
         ["sensor_id", "dma_id", "feed_status", "last_live_at", "updated_as_of"])
    copy("critical_sites", "critical_sites", ["site_id", "name", "site_type", "dma_id", "lat", "lon"])
    copy("crews", "crews", ["crew_id", "crew_name", "crew_type", "assignee_role", "shift", "shift_start", "shift_end",
                            "status", "base_zone_code", "max_jobs_per_shift"])
    copy("landmark_gazetteer", "landmarks", ["landmark_id", "landmark", "aliases", "dma_id", "lat", "lon"])
    for key in ("as_of", "global_ingest_status"):          # the API does not store baseline_as_of
        v = a.execute("SELECT value FROM app_state WHERE key = ?", (key,)).fetchone()
        if v:
            c.execute("INSERT INTO app_state(key, value) VALUES (?, ?)", (key, v[0]))
    c.commit()
    return c


@lru_cache(maxsize=None)
def both(scenarios=()):
    a = connect(":memory:")
    rebuild(a, scenarios=list(scenarios))
    c = to_api_layout(a)
    return a, c


def snapshot(conn):
    tabs = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tabs}


# ---------------------------------------------------------------- both layouts give the same answer
@pytest.mark.parametrize("sc", [(), ("A",), ("B",), ("C",), ("D",), ("E",)])
def test_api_layout_and_ingest_layout_give_identical_queues(sc):
    a, c = both(sc)
    qa, qc = build_queue(a), build_queue(c)
    key = lambda q: [(i["rank"], i["dma_id"], i["priority_score"], i["pattern"], i["confidence"],
                      i["rank_frozen_at"], i["review_required"]) for i in q]       # noqa: E731
    assert key(qa) == key(qc)


def test_building_the_queue_does_not_change_the_api_database():
    _, c = both(("C",))
    before = snapshot(c)
    state = c.execute("SELECT key, value FROM app_state ORDER BY key").fetchall()
    build_queue(c)
    assert snapshot(c) == before
    assert c.execute("SELECT key, value FROM app_state ORDER BY key").fetchall() == state


def test_unknown_database_layout_raises():
    with pytest.raises(ValueError):
        build_queue(sqlite3.connect(":memory:"))


def test_ground_truth_tags_in_the_api_database_are_never_used():
    a, c = both(())
    base = [(i["dma_id"], i["priority_score"]) for i in build_queue(c)]
    c2 = to_api_layout(a)
    c2.execute("UPDATE dma_metrics SET ground_truth_tag = 'physical_leak_onset' WHERE dma_id = 'DMA-UTT-011'")
    c2.commit()
    assert [(i["dma_id"], i["priority_score"]) for i in build_queue(c2)] == base
    dst, _ = adapter.canonical(c2)
    # the shared layout has a ground_truth_tag column; the copy never fills it
    assert dst.execute("SELECT COUNT(*) FROM dma_metrics WHERE ground_truth_tag IS NOT NULL").fetchone()[0] == 0


# ---------------------------------------------------------------- contract
@pytest.mark.parametrize("sc", [(), ("A",), ("B",), ("C",), ("D",), ("E",)])
def test_every_item_validates_against_the_queue_item_contract(sc):
    _, c = both(sc)
    q = build_queue(c)
    assert [i["rank"] for i in q] == list(range(1, 9))
    for i in q:
        item = ContractItem.model_validate(i)
        assert item.pattern in PATTERNS and item.pattern_label
    json.dumps(q)                                   # serialisable


def test_blank_panels_are_filled():
    _, c = both(())
    for i in build_queue(c):
        assert i["factors"] and i["evidence"] and i["human_decisions"] and i["explanation_en"] and i["next_step"]
        assert len(i["role_outputs"]) == 4 and isinstance(i["alternatives"], list)


def test_factor_contributions_add_up_to_the_priority():
    for sc in ((), ("B",), ("C",)):
        _, c = both(sc)
        for i in build_queue(c):
            assert sum(f["contribution"] for f in i["factors"]) == pytest.approx(i["priority_score"], abs=0.002)


def test_confidence_band_matches_the_confidence():
    _, c = both(("C",))
    for i in build_queue(c):
        band = "high" if i["confidence"] >= 0.75 else "medium" if i["confidence"] >= 0.5 else "low"
        assert i["confidence_band"] == band


# ---------------------------------------------------------------- scenario behaviour through the adapter
def _by(q):
    return {i["dma_id"]: i for i in q}


def test_scenario_c_freshness_and_frozen_times_reach_the_api_fields():
    _, c = both(("C",))
    q = _by(build_queue(c))
    assert (q[GUL]["freshness"], q[MDP7]["freshness"], q[DHN]["freshness"]) == ("stale", "offline", "live")
    assert q[GUL]["rank_frozen_at"] == "2025-12-01T14:32:00Z" and q[MDP7]["rank_frozen_at"] == "2025-12-01T10:05:00Z"
    assert q[GUL]["confidence"] <= 0.6 and q[MDP7]["confidence"] <= 0.35 and q[GUL]["review_required"]


def test_pattern_labels_for_the_scenarios():
    got = {sc: _by(build_queue(both(sc)[1])) for sc in (("A",), ("B",), ("D",), ("E",))}
    assert got[("A",)][JTR]["pattern"] == "billing_artifact"
    assert got[("B",)][DHN]["pattern"] == "report_cluster_unverified" and got[("B",)][DHN]["review_required"]
    assert got[("D",)][MDP7]["pattern"] == "multi_cause"
    assert got[("E",)][GUL]["pattern"] == "normal" and "closed" in got[("E",)][GUL]["next_step"].lower()
    assert got[("E",)][GUL]["rank"] > got[("E",)][MDP7]["rank"]


def test_disabled_roles_are_marked_down_and_lower_confidence():
    _, c = both(("B",))
    full = _by(build_queue(c))
    down = _by(build_queue(c, None, {"reports", "impact"}))
    for dma, it in down.items():
        status = {r["role"]: r["status"] for r in it["role_outputs"]}
        assert status["reports"] == "down" and status["impact"] == "down" and status["temporal"] != "down"
        assert it["review_required"] and any("Missing role" in cv for cv in it["caveats"])
    assert down[MDP7]["confidence"] < full[MDP7]["confidence"]


def test_the_top_leaks_get_a_suggested_crew_that_needs_confirmation():
    _, c = both(())
    q = build_queue(c)
    crews = [i["recommended_crew"] for i in q[:2]]
    assert all(cr and "CREW-N1" in cr and "needs human confirmation" in cr for cr in crews)
    assert all("A person decides" in i["next_step"] for i in q[:2])


def test_a_waiting_job_shows_why():
    _, c = both(("A",))
    jtr = _by(build_queue(c))[JTR]
    assert jtr["recommended_crew"] is None and any("waiting" in cv for cv in jtr["caveats"])


# ---------------------------------------------------------------- safe wording
@pytest.mark.parametrize("sc", [(), ("A",), ("B",), ("C",), ("D",), ("E",)])
def test_no_unsafe_words_anywhere_in_the_output(sc):
    text = json.dumps(build_queue(both(sc)[1]), ensure_ascii=False).lower()
    for banned in ("theft", "illegal", "confirmed", "culprit"):
        assert not re.search(banned, text), banned
