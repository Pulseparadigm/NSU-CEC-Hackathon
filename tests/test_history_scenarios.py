"""History generator and scenario replay A-E."""
import pytest

from app.ingest import connect, get_as_of, rebuild, replay
from app.ingest.history import build_history


@pytest.fixture()
def conn():
    c = connect(":memory:")
    rebuild(c)
    yield c
    c.close()


def q(conn, sql, *args):
    return conn.execute(sql, args).fetchall()


def test_every_dma_has_28_days_and_originals_untouched(conn):
    for dma_id, n in q(conn, "SELECT dma_id, COUNT(*) FROM dma_metrics WHERE ts LIKE '%T00:00:00Z' GROUP BY dma_id"):
        assert n == 28, dma_id
    assert q(conn, "SELECT COUNT(*) FROM dma_metrics WHERE source='original'")[0][0] == 17
    gul = q(conn, "SELECT night_flow_kl_h, source FROM dma_metrics WHERE dma_id='DMA-GUL-014' AND ts='2025-12-01T00:00:00Z'")
    assert [tuple(r) for r in gul] == [(21.5, "original")]


def test_history_is_deterministic_and_physical(conn):
    a, b = build_history(conn), build_history(conn)
    assert a == b
    for r in a:
        assert float(r["night_flow_kl_h"]) < float(r["inflow_kl"]) / 24


def test_generated_labels_are_separate(conn):
    tags = q(conn, "SELECT tag FROM validation_labels WHERE source = 'generated'")
    assert {t[0] for t in tags} >= {"billing_batch_artifact", "physical_leak_onset"}


def test_baseline_clock(conn):
    assert get_as_of(conn) == "2025-12-01T16:14:00Z"


def test_scenario_b_adds_reports_and_moves_clock(conn):
    out = replay(conn, "B")
    assert out[0].kind == "citizen_reports" and out[0].accepted == 10
    assert get_as_of(conn) == "2025-12-01T18:00:00Z"
    again = replay(conn, "B")
    assert again[0].accepted == 0 and "already applied" in again[0].notes[0]


def test_scenario_c_keeps_values_and_original_time(conn):
    replay(conn, "C")
    rows = q(conn, "SELECT dma_id, night_flow_kl_h, data_quality_flags, observed_at FROM dma_metrics WHERE source='overlay_flags' ORDER BY dma_id")
    assert [tuple(r) for r in rows] == [
        ("DMA-GUL-014", 21.5, "stale|estimated", "2025-12-01T00:00:00Z"),
        ("DMA-MDP-007", 23.4, "stale", "2025-12-01T00:00:00Z"),
    ]
    status = dict(q(conn, "SELECT dma_id, feed_status FROM sensor_status"))
    assert status == {"DMA-GUL-014": "stale", "DMA-MDP-007": "offline", "DMA-DHN-003": "live"}
    assert q(conn, "SELECT feed_status FROM pressure_events WHERE event_id='PE-4401'")[0][0] == "stale"
    assert q(conn, "SELECT value FROM app_state WHERE key='global_ingest_status'")[0][0] == "degraded"


def test_scenario_e_merges_by_wo_id_and_keeps_owner(conn):
    replay(conn, "E")
    wo = q(conn, "SELECT status, closed_at, resolution_code, assignee_role, dma_id FROM work_orders WHERE wo_id='WO-8831'")[0]
    assert tuple(wo) == ("closed", "2025-12-01T20:15:00Z", "leak_repaired", "crew_lead_night", "DMA-GUL-014")
    import json
    audit = q(conn, "SELECT details FROM audit_log WHERE entity_type='work_order' AND entity_id='WO-8831'")
    details = json.loads(audit[0][0])
    assert set(details) >= {"status", "closed_at", "resolution_code", "notes", "owner_preserved"}
    assert details["owner_preserved"] == "crew_lead_night"
    assert get_as_of(conn) == "2025-12-02T00:00:00Z"


def test_b_and_c_together_on_one_baseline(conn):
    replay(conn, "B")
    replay(conn, "C")
    assert get_as_of(conn) == "2025-12-01T18:00:00Z"


def test_clock_never_moves_backwards(conn):
    replay(conn, "D")
    replay(conn, "B")
    assert get_as_of(conn) == "2025-12-03T00:00:00Z"
