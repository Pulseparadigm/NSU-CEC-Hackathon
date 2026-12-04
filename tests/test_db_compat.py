"""Safeguards for the one-database layout (C's app/db.py + A's compatibility views).

If someone changes the schema, these fail early. Schema rule: only Member C changes app/db.py, and announces it first.
"""
import json

import pytest

from app import db as shared
from app.ingest import connect, rebuild
from app.ingest import db as ingest_db

SQUARE = {"type": "Polygon", "coordinates": [[[90.0, 23.0], [90.1, 23.0], [90.1, 23.1], [90.0, 23.1], [90.0, 23.0]]]}


@pytest.fixture()
def conn():
    c = connect(":memory:")
    rebuild(c)
    yield c
    c.close()


# ---------------------------------------------------------------- the citizen_reports view (A's name) over reports (C's table)
def test_insert_through_the_citizen_reports_view_lands_in_the_reports_table(conn):
    conn.execute("INSERT INTO citizen_reports (report_id, ts, channel, text, language, dma_id_hint) "
                 "VALUES ('Z-1', '2025-12-01T17:00:00Z', 'app', 'no water', 'en', 'DMA-GUL-014')")
    conn.commit()
    row = conn.execute("SELECT text, dma_id_hint, source, review_flag FROM reports WHERE report_id = 'Z-1'").fetchone()
    assert tuple(row) == ("no water", "DMA-GUL-014", "original", 0)
    assert conn.execute("SELECT text FROM citizen_reports WHERE report_id = 'Z-1'").fetchone()[0] == "no water"


def test_both_names_show_the_same_reports(conn):
    assert conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == conn.execute("SELECT COUNT(*) FROM citizen_reports").fetchone()[0] > 0
    assert (conn.execute("SELECT COUNT(*) FROM landmarks").fetchone()[0]
            == conn.execute("SELECT COUNT(*) FROM landmark_gazetteer").fetchone()[0] > 0)


def test_the_gazetteer_view_keeps_the_columns_the_roles_read(conn):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(landmark_gazetteer)")]
    assert {"landmark_id", "landmark", "aliases", "dma_id", "lat", "lon"} <= set(cols)


# ---------------------------------------------------------------- boundary triggers
def test_boundary_triggers_keep_dma_master_in_sync(conn):
    dma = "DMA-UTT-011"
    get = lambda: conn.execute("SELECT boundary_geojson FROM dma_master WHERE dma_id = ?", (dma,)).fetchone()[0]   # noqa: E731
    conn.execute("DELETE FROM dma_boundaries WHERE dma_id = ?", (dma,))
    assert get() is None
    conn.execute("INSERT INTO dma_boundaries (dma_id, geojson) VALUES (?, ?)", (dma, json.dumps(SQUARE)))
    assert json.loads(get())["type"] == "Polygon"
    moved = dict(SQUARE, coordinates=[[[91.0, 23.0], [91.1, 23.0], [91.1, 23.1], [91.0, 23.1], [91.0, 23.0]]])
    conn.execute("UPDATE dma_boundaries SET geojson = ? WHERE dma_id = ?", (json.dumps(moved), dma))
    assert json.loads(get())["coordinates"][0][0][0] == 91.0
    conn.execute("DELETE FROM dma_boundaries WHERE dma_id = ?", (dma,))
    assert get() is None


def test_polygons_reach_role_3_through_the_synced_column(conn):
    from app.roles.reports.mapping import Gazetteer
    assert {"DMA-GUL-014", "DMA-MDP-007"} <= set(Gazetteer.from_connection(conn).polygons)


# ---------------------------------------------------------------- data clock and state helpers
def test_data_clock_view_mirrors_app_state(conn):
    assert [tuple(r) for r in conn.execute("SELECT key, value FROM data_clock ORDER BY key")] == \
           [tuple(r) for r in conn.execute("SELECT key, value FROM app_state ORDER BY key")]
    assert conn.execute("SELECT value FROM data_clock WHERE key = 'as_of'").fetchone()[0]


def test_the_data_clock_view_is_read_only(conn):
    with pytest.raises(Exception):
        conn.execute("INSERT INTO data_clock (key, value) VALUES ('x', '1')")


def test_there_is_one_state_implementation_and_both_import_paths_agree(conn):
    shared.set_state(conn, "probe_a", "1")
    ingest_db.set_state(conn, "probe_b", "2")
    for helper in (shared, ingest_db):
        assert helper.get_state(conn, "probe_a") == "1" and helper.get_state(conn, "probe_b") == "2"
    assert conn.execute("SELECT value FROM data_clock WHERE key = 'probe_b'").fetchone()[0] == "2"
    assert ingest_db.get_state(conn, "as_of") == shared.get_state(conn, "as_of") is not None


def test_the_tables_the_fusion_reads_exist_in_the_shared_layout(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
    need = {"dma_master", "dma_metrics", "reports", "citizen_reports", "landmarks", "landmark_gazetteer", "work_orders",
            "pressure_events", "sensor_status", "critical_sites", "crews", "rank_snapshot", "app_state", "data_clock",
            "report_history", "validation_labels", "cases", "audit_log"}
    assert need <= names, need - names


def test_ground_truth_lives_only_in_validation_labels(conn):
    cols = {t: [c[1] for c in conn.execute(f"PRAGMA table_info({t})")] for t in ("dma_metrics", "reports", "report_history")}
    for t, c in cols.items():
        assert "ground_truth_tag" not in c or conn.execute("SELECT COUNT(*) FROM dma_metrics WHERE ground_truth_tag IS NOT NULL").fetchone()[0] == 0, t
