"""Edge cases with dummy data, from raw rows to the queue the API serves.

Every scenario goes through the same checks (`check`): the output is a valid QueueItem for every DMA, numbers are in range,
ranks are 1..n, the JSON has no NaN, nothing is dispatched automatically, wording is safe. Data goes through the real ingest
path where possible (bad rows are rejected and logged); direct SQL is used for things ingest would refuse, to prove the
roles and fusion survive anyway.
"""
import json
import random
import time
import unicodedata

import pytest

from app.contracts import QueueItem
from app.fusion import build_queue, policy
from app.ingest import connect, rebuild
from app.ingest.simulate import Case, case_db
from app.roles.reports import role3

DHN, UTT, GUL = "DMA-DHN-003", "DMA-UTT-011", "DMA-GUL-014"
AS_OF = "2025-12-02T00:00:00Z"
BANNED = ("theft", "illegal", "confirmed", "culprit")


# ---------------------------------------------------------------- helpers
def case(metrics=None, reports=None, feed=None, as_of=AS_OF, dma=DHN):
    return Case(case_id="EDGE", kind="normal", dma_id=dma, as_of=as_of, metrics=metrics or [], reports=reports or [],
                feed_status=feed)


def rep(i, text, ts="2025-12-01T23:30:00Z", language="en", channel="app", hint=DHN, lat=None, lon=None, dup=None,
        landmark="Dhanmondi 27"):
    return {"report_id": f"E-{i}", "ts": ts, "channel": channel, "text": text, "language": language, "landmark": landmark,
            "dma_id_hint": hint, "lat": lat, "lon": lon, "duplicate_of": dup}


def met(dma, ts, metered, night, inflow, flags="ok"):
    return {"dma_id": dma, "ts": ts, "metered_consumption_kl": metered, "night_flow_kl_h": night, "inflow_kl": inflow,
            "data_quality_flags": flags}


def check(conn, as_of=None, disabled=(), roles_ok=True):
    """Run the whole pipeline and assert the invariants. Returns (policy result, queue items)."""
    res = policy.run(conn, as_of=as_of, disabled_roles=tuple(disabled))
    items = build_queue(conn, as_of, set(disabled))
    n = conn.execute("SELECT COUNT(*) FROM dma_master").fetchone()[0]
    assert len(items) == n
    assert [i["rank"] for i in items] == list(range(1, n + 1))
    for i in items:
        QueueItem.model_validate(i)
        assert 0.0 <= i["priority_score"] <= 1.0 and 0.0 <= i["confidence"] <= 1.0
        assert i["explanation_en"] and i["next_step"] and i["human_decisions"]
        if i["alert_bn"]:
            assert unicodedata.is_normalized("NFC", i["alert_bn"])
    text = json.dumps(items, ensure_ascii=False, allow_nan=False).lower()      # raises on NaN / inf
    for w in BANNED:
        assert w not in text, w
    assert res["auto_dispatch"] is False and all(a["requires_human_confirmation"] for a in res["schedule"]["assigned"])
    if roles_ok and n:
        down = {k: v["error"] for k, v in res["roles_status"].items() if not v["ok"] and k not in disabled}
        assert not down, f"a role failed silently on odd data: {down}"
    return res, items


def by(items):
    return {i["dma_id"]: i for i in items}


def run_case(c, **kw):
    with case_db(c) as conn:
        return check(conn, c.as_of, **kw)


# ================================================================ reports
TEXTS = {
    "empty": "", "spaces": "   ", "emoji": "💧😡🚫", "punctuation": "!!!???...", "html": "<script>alert(1)</script> no water",
    "sql": "'; DROP TABLE reports; -- pani nai", "zero_width": "পানি‌ নেই", "rtl_override": "‮ pani nai",
    "newlines": "no\nwater\r\nat all", "tabs": "no\twater", "math_bold": "𝔫𝔬 𝔴𝔞𝔱𝔢𝔯", "bn_digits": "ধানমন্ডি ২৭ এ পানি নেই",
    "mixed_scripts": "ধানমন্ডি 27 no পানি", "very_long": "no water " * 4000, "single_char": "?", "only_place": "Dhanmondi 27",
    "bangla_decomposed": unicodedata.normalize("NFD", "পানির চাপ কম"), "bangla_composed": "পানির চাপ কম",
}


@pytest.mark.parametrize("name", sorted(TEXTS))
def test_odd_report_text_never_breaks_the_pipeline(name):
    text = TEXTS[name]
    with case_db(case(reports=[rep(1, text, language="mixed")])) as conn:
        res, items = check(conn, AS_OF)
        assert conn.execute("SELECT COUNT(*) FROM reports WHERE report_id LIKE 'E-%'").fetchone()[0] in (0, 1)   # kept or rejected
        assert conn.execute("SELECT COUNT(*) FROM dma_master").fetchone()[0] == 8          # tables intact after the SQL-looking text


def test_decomposed_and_composed_bangla_give_the_same_answer():
    a = role3.run  # noqa: F841
    from app.roles.reports.lexicon import classify
    assert classify(TEXTS["bangla_decomposed"]).subtype == classify(TEXTS["bangla_composed"]).subtype == "low_pressure"


def test_reports_with_null_text_channel_or_language_survive():
    with case_db(case()) as conn:
        conn.execute("INSERT INTO reports (report_id, ts, channel, text, language, dma_id_hint, source) "
                     "VALUES ('N-1', '2025-12-01T23:30:00Z', NULL, NULL, NULL, 'DMA-DHN-003', 'edge')")
        conn.execute("INSERT INTO reports (report_id, ts, channel, text, language, dma_id_hint, source) "
                     "VALUES ('N-2', '2025-12-01T23:31:00Z', NULL, 'no water', NULL, 'DMA-DHN-003', 'edge')")
        conn.commit()
        check(conn, AS_OF)


def test_reports_with_unparseable_timestamps_are_skipped_not_fatal():
    with case_db(case()) as conn:
        conn.execute("INSERT INTO reports (report_id, ts, channel, text, language, dma_id_hint, source) "
                     "VALUES ('T-1', 'not-a-time', 'app', 'no water', 'en', 'DMA-DHN-003', 'edge')")
        conn.commit()
        res, items = check(conn, AS_OF)
        assert res["roles_status"]["reports"]["ok"] is True


def test_invalid_report_fields_are_rejected_and_logged_not_stored():
    bad = [rep(1, "no water", language="xx"), rep(2, "no water", channel="telegram"), rep(3, "no water", ts="yesterday"),
           rep(4, "no water", lat=999, lon=999), rep(5, "no water", lat="north", lon="east")]
    with case_db(case(reports=bad)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM reports WHERE report_id LIKE 'E-%'").fetchone()[0] <= 1
        assert conn.execute("SELECT COUNT(*) FROM ingest_rejects").fetchone()[0] >= 6          # the 6 baseline rejects + these
        check(conn, AS_OF)


@pytest.mark.parametrize("hint", ["", "dma-dhn-003", "  DMA-DHN-003  ", "DMA-XXX-999", "DMA-DHN-003; DROP", None])
def test_odd_dma_hints_are_handled(hint):
    with case_db(case(reports=[rep(1, "Dhanmondi 27 no water", hint=hint)])) as conn:
        check(conn, AS_OF)


def test_duplicate_of_loops_self_references_and_chains_do_not_hang():
    rows = [rep(1, "no water", dup="E-2"), rep(2, "no water", dup="E-1"), rep(3, "no water", dup="E-3"),
            rep(4, "no water", dup="E-5"), rep(5, "no water", dup="E-6"), rep(6, "no water", dup="MISSING")]
    t0 = time.perf_counter()
    run_case(case(reports=rows))
    assert time.perf_counter() - t0 < 10


def test_a_report_flood_of_hundreds_in_one_minute_is_fast_and_flagged():
    rows = [rep(i, f"no water message {i % 7}", ts=f"2025-12-01T23:{30 + i // 60:02d}:{i % 60:02d}Z", channel=["app", "social"][i % 2])
            for i in range(600)]
    t0 = time.perf_counter()
    with case_db(case(reports=rows)) as conn:
        res, items = check(conn, AS_OF)
        d = by(res["queue"] + res["closed"])[DHN]
        assert d["facts"]["reports"]["burst"] is True and d["review_required"]
    assert time.perf_counter() - t0 < 20, "600 reports should not take long"


def test_every_report_identical_collapses_to_one_message():
    rows = [rep(i, "no water", ts=f"2025-12-01T23:{10 + i // 60:02d}:{i % 60:02d}Z") for i in range(60)]
    with case_db(case(reports=rows)) as conn:
        res, _ = check(conn, AS_OF)
        f = by(res["queue"] + res["closed"])[DHN]["facts"]["reports"]
        assert f["unique"] <= 2 and f["echo_ratio"] > 0.9


def test_future_and_ancient_reports_are_not_counted_as_current():
    rows = [rep(1, "no water", ts="2025-12-05T10:00:00Z"), rep(2, "no water", ts="2024-01-01T10:00:00Z")]
    with case_db(case(reports=rows)) as conn:
        res, _ = check(conn, AS_OF)
        assert by(res["queue"] + res["closed"])[DHN]["facts"]["reports"] is None


def test_report_exactly_at_the_24_hour_boundary():
    with case_db(case(reports=[rep(1, "no water", ts="2025-12-01T00:00:00Z"), rep(2, "no water", ts="2025-11-30T23:59:59Z")])) as conn:
        res, _ = check(conn, AS_OF)
        f = by(res["queue"] + res["closed"])[DHN]["facts"]["reports"]
        assert f is not None and f["total"] == 1


def test_ambiguous_reports_go_to_review_and_move_no_dma():
    rows = [rep(i, "pani nai in Mirpur", hint="", landmark="") for i in range(6)]
    with case_db(case(reports=rows)) as conn:
        res, _ = check(conn, AS_OF)
        assert len([r for r in role3.unassigned(conn, AS_OF) if r["report_id"].startswith("E-")]) == 6
        assert all(i["facts"]["reports"] is None or i["facts"]["reports"]["total"] <= 3 for i in res["queue"] if i["dma_id"] != "DMA-GUL-014")


def test_reports_with_no_coordinates_and_far_coordinates():
    rows = [rep(1, "no water", lat=None, lon=None), rep(2, "no water road b", lat=0.0, lon=0.0), rep(3, "no water road c", lat=23.7463, lon=90.3822)]
    run_case(case(reports=rows))


# ================================================================ metrics
@pytest.mark.parametrize("name,row", [
    ("zero_inflow", met(UTT, "2025-12-02T00:00:00Z", 398, 11.2, 0)),
    ("all_zero", met(UTT, "2025-12-02T00:00:00Z", 0, 0, 0)),
    ("huge", met(UTT, "2025-12-02T00:00:00Z", 1e9, 1e8, 1e9)),
    ("tiny", met(UTT, "2025-12-02T00:00:00Z", 1e-9, 1e-9, 1e-9)),
    ("night_above_hourly_inflow", met(UTT, "2025-12-02T00:00:00Z", 398, 500, 405)),
    ("billed_far_above_inflow", met(UTT, "2025-12-02T00:00:00Z", 5000, 11.2, 405, "billing_batch")),
    ("stale_estimated", met(UTT, "2025-12-02T00:00:00Z", 398, 11.2, 405, "stale|estimated")),
    ("interpolated", met(UTT, "2025-12-02T00:00:00Z", 398, 11.2, 405, "interpolated")),
    ("leak_and_artifact_same_day", met(UTT, "2025-12-02T00:00:00Z", 700, 25, 405, "billing_batch")),
    ("missing_inflow", {"dma_id": UTT, "ts": "2025-12-02T00:00:00Z", "metered_consumption_kl": 398, "night_flow_kl_h": 11.2, "data_quality_flags": "ok"}),
])
def test_odd_metric_rows(name, row):
    res, items = run_case(case(metrics=[row], dma=UTT))
    assert by(items)[UTT]["confidence"] <= 0.95


@pytest.mark.parametrize("row", [
    met(UTT, "2025-12-02T00:00:00Z", -50, 11.2, 405), met(UTT, "2025-12-02T00:00:00Z", "abc", 11.2, 405),
    met(UTT, "2025-12-02T00:00:00Z", "nan", 11.2, 405), met(UTT, "2025-12-02T00:00:00Z", "inf", 11.2, 405),
    met(UTT, "not-a-date", 398, 11.2, 405), met("DMA-NOPE-001", "2025-12-02T00:00:00Z", 398, 11.2, 405),
    met(UTT, "2025-12-02T00:00:00Z", 398, 11.2, 405, "made_up_flag"), met("", "2025-12-02T00:00:00Z", 398, 11.2, 405),
])
def test_invalid_metric_rows_are_rejected_and_the_queue_is_unchanged(row):
    with case_db(case()) as conn:
        _, clean = check(conn, AS_OF)
    with case_db(case(metrics=[row], dma=UTT)) as conn:
        rej0 = conn.execute("SELECT COUNT(*) FROM ingest_rejects").fetchone()[0]
        _, items = check(conn, AS_OF)
        assert conn.execute("SELECT COUNT(*) FROM dma_metrics WHERE ts = '2025-12-02T00:00:00Z' AND dma_id = ?", (UTT,)).fetchone()[0] == 0
        assert rej0 >= 7
    assert [(i["dma_id"], i["priority_score"]) for i in clean] == [(i["dma_id"], i["priority_score"]) for i in items]


def test_a_duplicate_metric_row_is_rejected_not_overwritten():
    with case_db(case(metrics=[met(UTT, "2025-12-01T00:00:00Z", 1, 1, 1)], dma=UTT)) as conn:
        assert conn.execute("SELECT metered_consumption_kl FROM dma_metrics WHERE dma_id = ? AND ts = '2025-12-01T00:00:00Z'", (UTT,)).fetchone()[0] == 398.0
        check(conn, AS_OF)


def test_a_dma_with_one_row_and_no_history_gets_low_confidence():
    with case_db(case()) as conn:
        conn.execute("INSERT INTO dma_master (dma_id, name, zone_code, centroid_lat, centroid_lon, population_est) "
                     "VALUES ('DMA-NEW-999', 'New zone', 'NEW', 23.8, 90.4, 1000)")
        conn.execute("INSERT INTO dma_metrics (dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, data_quality_flags, source) "
                     "VALUES ('DMA-NEW-999', '2025-12-01T00:00:00Z', 100, 5, 110, 'ok', 'edge')")
        conn.commit()
        res, items = check(conn, AS_OF)
        assert by(items)["DMA-NEW-999"]["confidence"] <= 0.9


def test_a_dma_with_no_metrics_at_all():
    with case_db(case()) as conn:
        conn.execute("INSERT INTO dma_master (dma_id, name, zone_code, centroid_lat, centroid_lon, population_est) "
                     "VALUES ('DMA-EMP-001', 'Empty zone', 'EMP', 23.8, 90.4, NULL)")
        conn.commit()
        check(conn, AS_OF)


@pytest.mark.xfail(reason="Member A, app/roles/temporal.py: a metric row dated after the data clock still influences today's decision (found by this edge test; Role 1 should ignore rows with ts > as_of)", strict=True)
def test_future_metric_rows_do_not_change_todays_decision():
    with case_db(case()) as conn:
        _, base = check(conn, AS_OF)
    with case_db(case(metrics=[met(UTT, "2025-12-20T00:00:00Z", 9999, 999, 9999)], dma=UTT)) as conn:
        _, items = check(conn, AS_OF)
    assert by(items)[UTT]["priority_score"] == by(base)[UTT]["priority_score"]


def test_a_flat_series_with_zero_variance_then_a_small_step():
    with case_db(case()) as conn:
        conn.execute("DELETE FROM dma_metrics WHERE dma_id = ?", (UTT,))
        for d in range(1, 29):
            conn.execute("INSERT INTO dma_metrics (dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, data_quality_flags, source) "
                         "VALUES (?, ?, 400, 10, 410, 'ok', 'edge')", (UTT, f"2025-11-{d:02d}T00:00:00Z"))
        conn.execute("INSERT INTO dma_metrics (dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, data_quality_flags, source) "
                     "VALUES (?, '2025-12-01T00:00:00Z', 400, 10.3, 410, 'ok', 'edge')", (UTT,))
        conn.commit()
        check(conn, "2025-12-01T12:00:00Z")


def test_gaps_in_the_history():
    with case_db(case()) as conn:
        conn.execute("DELETE FROM dma_metrics WHERE dma_id = ? AND substr(ts, 9, 2) IN ('03','04','05','10','11','12','13')", (UTT,))
        conn.commit()
        check(conn, AS_OF)


# ================================================================ work orders, sensors, crews, sites
def test_work_order_oddities():
    with case_db(case()) as conn:
        w = "INSERT INTO work_orders (wo_id, dma_id, opened_at, type, status, priority_hint, sla_hours_remaining, assignee_role, closed_at, resolution_code) VALUES (?,?,?,?,?,?,?,?,?,?)"
        conn.execute(w, ("W-1", UTT, "2025-11-01T00:00:00Z", "suspected_leak", "open", "high", None, "null", None, None))
        conn.execute(w, ("W-2", UTT, "2025-12-01T00:00:00Z", "suspected_leak", "open", "high", 0, None, None, None))
        conn.execute(w, ("W-3", UTT, "2025-12-01T00:00:00Z", "suspected_leak", "open", "high", -500, "crew_lead_night", None, None))
        conn.execute(w, ("W-4", UTT, "2025-12-01T00:00:00Z", "suspected_leak", "closed", "low", 5, None, None, "leak_repaired"))   # closed, no closed_at
        conn.execute(w, ("W-5", UTT, "2025-12-01T00:00:00Z", "mystery_type", "weird_status", "low", 5, None, None, None))
        conn.commit()
        check(conn, AS_OF)


def test_pressure_event_and_sensor_oddities():
    with case_db(case()) as conn:
        conn.execute("INSERT INTO pressure_events (event_id, dma_id, ts_start, ts_end, severity, pressure_kpa, sensor_id, feed_status) "
                     "VALUES ('P-1', ?, '2025-12-01T10:00:00Z', '2025-12-01T08:00:00Z', 'high', 100, 'S-1', NULL)", (UTT,))
        conn.execute("INSERT INTO pressure_events (event_id, dma_id, ts_start, ts_end, severity, pressure_kpa, sensor_id, feed_status) "
                     "VALUES ('P-2', ?, '2025-12-01T10:00:00Z', NULL, 'unknown_level', 0, NULL, 'live')", (UTT,))
        conn.execute("INSERT INTO sensor_status (sensor_id, dma_id, feed_status, last_live_at, updated_as_of) VALUES ('S-9', ?, 'stale', NULL, NULL)", (DHN,))
        conn.execute("INSERT INTO sensor_status (sensor_id, dma_id, feed_status, last_live_at, updated_as_of) VALUES ('S-8', ?, 'offline', '2030-01-01T00:00:00Z', ?)", (GUL, AS_OF))
        conn.commit()
        check(conn, AS_OF)


@pytest.mark.xfail(reason="Member A, app/roles/hydraulic.py: a pressure event with a NULL pressure_kpa crashes Role 2 (the schema "
                          "requires the value, so only bypassed validation can produce it)", strict=True)
def test_a_pressure_event_without_a_pressure_value():
    with case_db(case()) as conn:
        conn.execute("INSERT INTO pressure_events (event_id, dma_id, ts_start, ts_end, severity, pressure_kpa, sensor_id, feed_status) "
                     "VALUES ('P-3', ?, '2025-12-01T10:00:00Z', NULL, 'high', NULL, NULL, 'live')", (UTT,))
        conn.commit()
        check(conn, AS_OF)


def test_every_sensor_offline_is_degraded_but_valid():
    with case_db(case()) as conn:
        for n, (dma,) in enumerate(conn.execute("SELECT dma_id FROM dma_master").fetchall()):
            conn.execute("INSERT OR REPLACE INTO sensor_status (sensor_id, dma_id, feed_status, last_live_at, updated_as_of) VALUES (?, ?, 'offline', '2025-12-01T00:00:00Z', ?)", (f"S-{n}", dma, AS_OF))
        conn.commit()
        res, items = check(conn, AS_OF)
        assert res["degraded"] and all(i["confidence"] <= 0.35 or i["pattern"] in ("normal", "unknown") or not i["rank_frozen_at"] for i in res["queue"])


@pytest.mark.parametrize("sql", [
    "UPDATE crews SET max_jobs_per_shift = 0", "UPDATE crews SET max_jobs_per_shift = NULL", "UPDATE crews SET status = 'busy'",
    "UPDATE crews SET shift_start = NULL, shift_end = NULL", "UPDATE crews SET shift_end = '2000-01-01T00:00:00Z'",
    "UPDATE crews SET crew_type = 'mystery_team'", "DELETE FROM crews",
])
def test_crew_oddities_never_crash_scheduling(sql):
    with case_db(case()) as conn:
        conn.execute(sql)
        conn.commit()
        res, items = check(conn, AS_OF)
        if sql in ("DELETE FROM crews", "UPDATE crews SET status = 'busy'", "UPDATE crews SET max_jobs_per_shift = 0",
                   "UPDATE crews SET max_jobs_per_shift = NULL", "UPDATE crews SET shift_start = NULL, shift_end = NULL"):
            assert not res["schedule"]["assigned"]


@pytest.mark.parametrize("sql", [
    "DELETE FROM critical_sites", "UPDATE critical_sites SET lat = NULL, lon = NULL", "UPDATE critical_sites SET site_type = 'mystery'",
    "UPDATE dma_master SET population_est = NULL", "UPDATE dma_master SET population_est = 0",
])
def test_impact_inputs_missing_or_odd(sql):
    with case_db(case()) as conn:
        conn.execute(sql)
        conn.commit()
        res, items = check(conn, AS_OF)
        assert res["roles_status"]["impact"]["ok"] is True


def test_a_site_exactly_at_400_m_counts_and_just_beyond_does_not():
    from app.ranking.impact import _sites
    with case_db(case()) as conn:
        lat0, lon0 = conn.execute("SELECT centroid_lat, centroid_lon FROM dma_master WHERE dma_id = ?", (DHN,)).fetchone()
        conn.execute("DELETE FROM critical_sites")
        for sid, off in (("S-IN", 0.0035), ("S-OUT", 0.0040)):       # about 390 m and 445 m north
            conn.execute("INSERT INTO critical_sites (site_id, name, site_type, dma_id, lat, lon) VALUES (?, ?, 'clinic', ?, ?, ?)", (sid, sid, DHN, lat0 + off, lon0))
        conn.commit()
        found, _ = _sites(conn, DHN, (lat0, lon0), None)
        assert [s["site_id"] for s in found] == ["S-IN"]


# ================================================================ empty, broken or extreme databases and clocks
def test_an_empty_database_gives_an_empty_valid_answer():
    conn = connect(":memory:")
    res = policy.run(conn)
    assert res["queue"] == [] and res["auto_dispatch"] is False
    assert build_queue(conn, None, set()) == []
    conn.close()


def test_a_database_with_dmas_but_no_data_clock():
    conn = connect(":memory:")
    rebuild(conn)
    conn.execute("DELETE FROM app_state WHERE key = 'as_of'")
    conn.commit()
    check(conn, None)
    conn.close()


@pytest.mark.parametrize("as_of", ["2020-01-01T00:00:00Z", "2030-01-01T00:00:00Z", "2025-12-01T16:14:00Z"])
def test_clock_before_all_data_far_in_the_future_and_at_the_baseline(as_of):
    with case_db(case()) as conn:
        check(conn, as_of)


def test_unknown_role_names_in_disabled_roles_are_ignored():
    with case_db(case()) as conn:
        res, items = check(conn, AS_OF, disabled=("nonsense", "temporal"))
        assert res["roles_status"]["temporal"]["ok"] is False and "nonsense" not in res["roles_status"]


def test_all_roles_disabled_on_odd_data_still_gives_a_valid_queue():
    with case_db(case(reports=[rep(1, TEXTS["html"])])) as conn:
        res, items = check(conn, AS_OF, disabled=policy.ROLE_NAMES)
        assert all(i["review_required"] for i in items)


@pytest.mark.parametrize("bad", [5.0, -1.0, 1e9, 0.0, 1.0])
def test_snapshot_values_out_of_range_are_kept_inside_0_to_1(bad):
    with case_db(case()) as conn:
        conn.execute("INSERT OR REPLACE INTO sensor_status (sensor_id, dma_id, feed_status, last_live_at, updated_as_of) VALUES ('S-1', ?, 'stale', '2025-12-01T00:00:00Z', ?)", (GUL, AS_OF))
        conn.execute("INSERT OR REPLACE INTO rank_snapshot (dma_id, priority_score, rank, as_of) VALUES (?, ?, 1, ?)", (GUL, bad, AS_OF))
        conn.commit()
        _, items = check(conn, AS_OF)
        assert 0.0 <= by(items)[GUL]["priority_score"] <= 1.0


def test_snapshot_with_non_numeric_priority_is_ignored():
    with case_db(case()) as conn:
        conn.execute("INSERT OR REPLACE INTO sensor_status (sensor_id, dma_id, feed_status, last_live_at, updated_as_of) VALUES ('S-1', ?, 'stale', '2025-12-01T00:00:00Z', ?)", (GUL, AS_OF))
        conn.execute("INSERT OR REPLACE INTO rank_snapshot (dma_id, priority_score, rank, as_of) VALUES (?, 'not-a-number', 1, ?)", (GUL, AS_OF))
        conn.commit()
        check(conn, AS_OF)


def test_ties_are_ordered_the_same_way_every_time():
    with case_db(case()) as conn:
        a = [i["dma_id"] for i in check(conn, AS_OF)[1]]
        b = [i["dma_id"] for i in check(conn, AS_OF)[1]]
    assert a == b


def test_more_leaks_than_crews_schedules_only_the_capacity_and_queues_the_rest():
    metrics = []
    with case_db(case()) as conn:
        dmas = [r[0] for r in conn.execute("SELECT dma_id FROM dma_master")]
    for dma in dmas:
        metrics.append(met(dma, "2025-12-02T00:00:00Z", 450, 40, 800))      # a strong leak signal everywhere
    with case_db(case(metrics=metrics)) as conn:
        res, items = check(conn, AS_OF)
        assigned = res["schedule"]["assigned"]
        assert len(assigned) <= 2 and len(assigned) + len(res["schedule"]["waiting"]) >= 3


def test_unusual_dma_name_and_area_text_in_the_explanation():
    with case_db(case()) as conn:
        conn.execute("UPDATE dma_master SET name = ? WHERE dma_id = ?", ("Zone 💧 <b>X</b> ধানমন্ডি", DHN))
        conn.commit()
        check(conn, AS_OF)


# ================================================================ random fuzz
WORDS = ["no", "water", "pani", "nai", "low", "pressure", "chap", "kom", "পানি", "নেই", "চাপ", "কম", "drain", "dry", "help",
         "Dhanmondi", "27", "Mirpur", "Beribadh", "বেড়িবাঁধ", "💧", "!!!", "", "x" * 50, "২৭", "ধানমন্ডি"]


def random_case(rng):
    dmas = ["DMA-DHN-003", "DMA-UTT-011", "DMA-JTR-002", "DMA-BRD-005", "DMA-MOT-012", "DMA-MDP-019", GUL, "DMA-MDP-007"]
    metrics = [met(rng.choice(dmas), "2025-12-02T00:00:00Z", round(rng.uniform(0, 2000), 1), round(rng.uniform(0, 80), 1),
                   round(rng.uniform(0, 2500), 1), rng.choice(["ok", "ok", "billing_batch", "stale", "estimated"]))
               for _ in range(rng.randint(0, 5))]
    reports = [rep(i, " ".join(rng.choice(WORDS) for _ in range(rng.randint(0, 8))),
                   ts=f"2025-12-01T{rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}:00Z", language=rng.choice(["bn", "en", "mixed"]),
                   channel=rng.choice(["app", "call_center", "social", "ward_booth"]), hint=rng.choice(dmas + ["", None]),
                   lat=rng.choice([None, 23.75 + rng.random() / 50]), lon=rng.choice([None, 90.37 + rng.random() / 50]),
                   dup=rng.choice([None, None, "E-0", "E-1"])) for i in range(rng.randint(0, 40))]
    feed = None
    if rng.random() < 0.3:
        feed = {"global_ingest_status": rng.choice(["ok", "degraded"]), "sensors": [
            {"sensor_id": f"SNS-F{n}", "dma_id": d, "feed_status": rng.choice(["live", "stale", "offline"]),
             "last_live_at": f"2025-12-01T{rng.randint(0, 23):02d}:00:00Z"} for n, d in enumerate(rng.sample(dmas, 3))]}
    return case(metrics=metrics, reports=reports, feed=feed, as_of=rng.choice([AS_OF, "2025-12-02T09:00:00Z", "2025-12-01T20:00:00Z"]))


@pytest.mark.parametrize("seed", range(40))
def test_random_mixtures_keep_every_invariant(seed):
    rng = random.Random(seed)
    c = random_case(rng)
    disabled = tuple(rng.sample(policy.ROLE_NAMES, rng.randint(0, 2)))
    run_case(c, disabled=disabled)
