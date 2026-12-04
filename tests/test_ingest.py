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


def test_baseline_counts(loaded):
    conn, results = loaded
    expected = {
        "dma_master.csv": 8, "dma_metrics.csv": 17, "citizen_reports.csv": 5, "work_orders.csv": 4,
        "pressure_events.csv": 3, "critical_sites.csv": 5, "crews.csv": 5, "landmark_gazetteer.csv": 8,
    }
    for name, n in expected.items():
        assert results[name].accepted == n, name
        assert results[name].rejected == 0, (name, results[name].rejects)
    assert count(conn, "dma_metrics", "source = 'original'") == 17


def test_invalid_ingest_all_rejected_and_logged(loaded):
    conn, results = loaded
    res = results["invalid_ingest.csv"]
    assert (res.accepted, res.rejected) == (0, 6)
    rows = conn.execute(
        "SELECT row_number, reasons_json FROM ingest_rejects WHERE source_file = 'samples/invalid_ingest.csv' ORDER BY row_number"
    ).fetchall()
    assert len(rows) == 6
    reasons = {r[0]: " ".join(json.loads(r[1])) for r in rows}
    assert "minimum" in reasons[1]                 # negative consumption
    assert "timestamp" in reasons[2]               # bad timestamp
    assert "unknown DMA" in reasons[3]             # DMA-XXX-999
    assert "unknown_flag" in reasons[4]            # flag outside the enum
    assert "not a number" in reasons[5]            # 'abc'
    assert "dma_id" in reasons[6] and "required" in reasons[6]  # empty dma_id
    # Every reject is a single, clear reason (no duplicated messages)
    assert all(len(json.loads(r[1])) == 1 for r in rows)


def test_null_assignee_is_null(loaded):
    conn, _ = loaded
    unassigned = {r[0] for r in conn.execute("SELECT wo_id FROM work_orders WHERE assignee_role IS NULL")}
    assert unassigned == {"WO-9100", "WO-9155"}


def test_flags_split_and_ground_truth_kept_out_of_metrics(loaded):
    conn, _ = loaded
    cols = [r[1] for r in conn.execute("PRAGMA table_info(dma_metrics)")]
    assert "ground_truth_tag" not in cols
    flag = conn.execute(
        "SELECT data_quality_flags FROM dma_metrics WHERE dma_id='DMA-DHN-003' AND ts='2025-11-30T00:00:00Z'"
    ).fetchone()[0]
    assert flag == "billing_batch"
    assert count(conn, "validation_labels") == 5


def test_open_pressure_event_and_boundaries(loaded):
    conn, _ = loaded
    assert conn.execute("SELECT ts_end FROM pressure_events WHERE event_id='PE-4401'").fetchone()[0] is None
    assert count(conn, "dma_master", "boundary_geojson IS NOT NULL") == 2


def test_bangla_text_round_trips(loaded):
    conn, _ = loaded
    text = conn.execute("SELECT text FROM citizen_reports WHERE report_id='RPT-1001'").fetchone()[0]
    assert text.startswith("মোহাম্মদপুর")


def test_duplicate_rows_rejected(loaded):
    conn, _ = loaded
    row = {"dma_id": "DMA-GUL-014", "ts": "2025-12-01T00:00:00Z", "metered_consumption_kl": "1",
           "night_flow_kl_h": "1", "inflow_kl": "2", "data_quality_flags": "ok"}
    res = ingest_rows(conn, "dma_metrics", [row], source="api")
    assert res.rejected == 1 and "duplicate" in res.rejects[0]["reasons"][0]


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
