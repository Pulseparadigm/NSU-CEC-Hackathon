"""Ingest: baseline loads, invalid rows are rejected with reasons, nothing is silently fixed."""
import json

import pytest

from app.ingest import connect, ingest_rows, load_baseline, validate_row


@pytest.fixture()
def conn():
    c = connect(":memory:")
    yield c
    c.close()


@pytest.fixture()
def loaded(conn):
    return conn, load_baseline(conn)


def count(conn, table, where="1=1", args=()):
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", args).fetchone()[0]


def by(results, kind, source="original"):
    return next(r for r in results if r.kind == kind and r.source == source)


def test_baseline_counts(loaded):
    conn, results = loaded
    expected = {
        "dma_master": 8, "dma_metrics": 17, "citizen_reports": 5, "work_orders": 4,
        "pressure_events": 3, "critical_sites": 5, "crews": 5, "landmark_gazetteer": 8,
    }
    for kind, n in expected.items():
        assert by(results, kind).accepted == n, kind
        assert by(results, kind).rejected == 0, (kind, by(results, kind).rejects)
    assert count(conn, "dma_metrics", "source = 'original'") == 17
    assert count(conn, "reports") == 5 and count(conn, "landmarks") == 8


def test_invalid_ingest_all_rejected_and_logged(loaded):
    conn, results = loaded
    res = by(results, "dma_metrics", "invalid_ingest")
    assert (res.accepted, res.rejected) == (0, 6)
    rows = conn.execute(
        "SELECT row_number, reason, raw FROM ingest_rejects WHERE source = 'invalid_ingest' ORDER BY row_number"
    ).fetchall()
    assert len(rows) == 6
    reasons = {r[0]: r[1] for r in rows}
    assert "minimum of 0" in reasons[1]            # negative consumption
    assert "invalid UTC timestamp" in reasons[2]   # bad timestamp
    assert "unknown DMA" in reasons[3]             # DMA-XXX-999
    assert "unknown_flag" in reasons[4]            # flag outside the enum
    assert "not of type 'number'" in reasons[5]    # 'abc'
    assert "'dma_id' is a required property" in reasons[6]  # empty dma_id
    # Every reject is a single, clear reason (no duplicated messages) and keeps the raw row
    assert all(";" not in r[1] for r in rows)
    assert json.loads(rows[4][2])["metered_consumption_kl"] == "abc"


def test_null_assignee_is_null(loaded):
    conn, _ = loaded
    unassigned = {r[0] for r in conn.execute("SELECT wo_id FROM work_orders WHERE assignee_role IS NULL")}
    assert unassigned == {"WO-9100", "WO-9155"}


def test_flags_split_and_ground_truth_kept_out_of_metrics(loaded):
    conn, _ = loaded
    # the shared schema has a ground_truth_tag column; A's ingest always leaves it empty (checked below)
    flag = conn.execute(
        "SELECT data_quality_flags FROM dma_metrics WHERE dma_id='DMA-DHN-003' AND ts='2025-11-30T00:00:00Z'"
    ).fetchone()[0]
    assert flag == "billing_batch"
    assert count(conn, "validation_labels", "source = 'original'") == 5
    assert count(conn, "dma_metrics", "ground_truth_tag IS NOT NULL") == 0


def test_open_pressure_event_and_boundaries(loaded):
    conn, _ = loaded
    assert conn.execute("SELECT ts_end FROM pressure_events WHERE event_id='PE-4401'").fetchone()[0] is None
    assert count(conn, "dma_boundaries") == 2


def test_bangla_text_round_trips(loaded):
    conn, _ = loaded
    text = conn.execute("SELECT text FROM reports WHERE report_id='RPT-1001'").fetchone()[0]
    assert text.startswith("মোহাম্মদপুর")


def test_duplicate_rows_rejected(loaded):
    conn, _ = loaded
    row = {"dma_id": "DMA-GUL-014", "ts": "2025-12-01T00:00:00Z", "metered_consumption_kl": "1",
           "night_flow_kl_h": "1", "inflow_kl": "2", "data_quality_flags": "ok"}
    res = ingest_rows(conn, "dma_metrics", [row], source="api")
    assert res.rejected == 1 and "duplicate" in res.rejects[0].reason


def test_pipe_flags_and_json_input():
    clean, reasons = validate_row("dma_metrics", {
        "dma_id": "DMA-GUL-014", "ts": "2025-12-01T18:00:00+06:00", "metered_consumption_kl": 700,
        "night_flow_kl_h": "21.5", "data_quality_flags": "stale|estimated",
    }, {"DMA-GUL-014"})
    assert reasons == []
    assert clean["data_quality_flags"] == ["stale", "estimated"]
    assert clean["ts"] == "2025-12-01T12:00:00Z"  # normalised to UTC


def test_timestamp_without_timezone_rejected():
    _, reasons = validate_row("dma_metrics", {
        "dma_id": "DMA-GUL-014", "ts": "2025-12-01T00:00:00", "metered_consumption_kl": "1",
        "night_flow_kl_h": "1", "data_quality_flags": "ok",
    }, {"DMA-GUL-014"})
    assert reasons and "timestamp" in reasons[0]
