"""Role 1 (temporal) and Role 2 (hydraulic) on the Data_Pack cases and scenarios."""
import pytest

from app.ingest import connect, rebuild
from app.ingest.holdout import run_selftest
from app.roles import hydraulic, temporal


def build(*scenarios):
    c = connect(":memory:")
    rebuild(c, scenarios=scenarios)
    return c


@pytest.fixture(scope="module")
def base():
    return build()


def t(conn, dma, as_of=None):
    return temporal.assess_dma(conn, dma, as_of)


def test_gul_leak(base):
    o = t(base, "DMA-GUL-014")
    assert o["pattern"] == "suspected_physical_loss" and o["score"] > 0.7
    assert o["details"]["onset_day"] == "2025-11-29"
    assert set(o) >= {"dma_id", "role", "score", "evidence", "freshness", "confidence", "as_of"}


def test_dhn_billing_artifact_not_leak(base):
    o = t(base, "DMA-DHN-003", "2025-11-30T00:00:00Z")
    assert o["pattern"] == "billing_artifact" and o["score"] < 0.1


def test_mdp007_heat_then_leak(base):
    assert t(base, "DMA-MDP-007", "2025-11-29T00:00:00Z")["pattern"] == "demand_surge"
    assert t(base, "DMA-MDP-007", "2025-11-30T00:00:00Z")["pattern"] == "suspected_physical_loss"


def test_quiet_dmas_are_normal(base):
    for dma in ("DMA-UTT-011", "DMA-BRD-005", "DMA-MOT-012", "DMA-MDP-019", "DMA-JTR-002"):
        assert t(base, dma)["pattern"] == "normal", dma


def test_generated_history_events_detected(base):
    assert t(base, "DMA-MOT-012", "2025-11-11T00:00:00Z")["pattern"] == "suspected_physical_loss"
    assert t(base, "DMA-BRD-005", "2025-11-15T00:00:00Z")["pattern"] == "billing_artifact"


def test_scenario_a_jtr_artifact():
    assert t(build("A"), "DMA-JTR-002")["pattern"] == "billing_artifact"


def test_scenario_b_metrics_flat():
    o = t(build("B"), "DMA-DHN-003")
    assert o["pattern"] == "normal" and o["score"] == 0


def test_scenario_c_stale_caps_confidence():
    c = build("C")
    for dma, sensor in (("DMA-GUL-014", "stale"), ("DMA-MDP-007", "offline")):
        o = t(c, dma)
        assert o["freshness"] == "stale" and o["confidence"] <= 0.5
        h = hydraulic.assess_dma(c, dma)
        assert h["freshness"] == sensor and h["confidence"] <= 0.5
    assert hydraulic.assess_dma(c, "DMA-DHN-003")["freshness"] == "live"


def test_scenario_d_multi_cause():
    c = build("D")
    assert t(c, "DMA-MDP-007")["pattern"] == "suspected_loss_with_demand_surge"  # name fusion (Member B) reads
    assert temporal.score(c, "DMA-MDP-007").pattern == "multi_cause"           # shared contract name


def test_scenario_e_gul_drops():
    before, after = build(), build("E")
    assert t(after, "DMA-GUL-014")["score"] < 0.1 < t(before, "DMA-GUL-014")["score"]
    assert hydraulic.assess_dma(after, "DMA-GUL-014")["score"] < hydraulic.assess_dma(before, "DMA-GUL-014")["score"]


def test_hydraulic_gul_has_open_event_and_old_wo(base):
    h = hydraulic.assess_dma(base, "DMA-GUL-014")
    assert h["details"]["pressure_events"][0]["event_id"] == "PE-4401"
    assert h["details"]["open_work_orders"][0]["wo_id"] == "WO-8831"
    assert h["score"] > hydraulic.assess_dma(base, "DMA-BRD-005")["score"]


def test_unassigned_wo_shown_as_unassigned(base):
    h = hydraulic.assess_dma(base, "DMA-JTR-002")
    assert h["details"]["open_work_orders"][0]["owner"] == "unassigned"


def test_holdout_selftest():
    report = run_selftest(build())
    assert report["passed"], report


def test_score_returns_shared_contract(base):
    from app.contracts import RoleOutput
    for mod in (temporal, hydraulic):
        out = mod.score(base, "DMA-GUL-014")
        assert isinstance(out, RoleOutput) and out.role == mod.ROLE and 0 <= out.score <= 1
        assert out.evidence and out.evidence[0].note


def test_roles_never_read_ground_truth():
    from pathlib import Path
    for f in ("temporal.py", "hydraulic.py"):
        src = (Path(__file__).resolve().parents[1] / "app" / "roles" / f).read_text(encoding="utf-8")
        assert "validation_labels" not in src.replace("Never reads `validation_labels`", "")
        assert "ground_truth" not in src


def test_role2_skips_a_pressure_event_without_a_pressure_value():
    """Found by Member B's edge tests: a NULL pressure_kpa (only possible if validation is bypassed) crashed Role 2.
    Such an event is skipped (no reading = no evidence), and the skip is named in the evidence."""
    conn = connect(":memory:")
    rebuild(conn)
    before = hydraulic.assess_dma(conn, "DMA-UTT-011", "2025-12-02T00:00:00Z")
    conn.execute("INSERT INTO pressure_events (event_id, dma_id, ts_start, ts_end, severity, pressure_kpa, sensor_id, feed_status)"
                 " VALUES ('P-NULL', 'DMA-UTT-011', '2025-12-01T10:00:00Z', NULL, 'high', NULL, NULL, 'live')")
    o = hydraulic.assess_dma(conn, "DMA-UTT-011", "2025-12-02T00:00:00Z")
    assert o["score"] == before["score"]                                   # the empty event adds nothing
    assert all(e["event_id"] != "P-NULL" for e in o["details"]["pressure_events"])
    assert any(e["code"] == "pressure_event_no_value" and "P-NULL" in e["text"] for e in o["evidence"])


def test_role1_ignores_rows_after_the_clock_it_is_given():
    """Role 1 must decide on data up to as_of only (callers must pass as_of; see B's fusion policy)."""
    conn = connect(":memory:")
    rebuild(conn)
    before = temporal.assess_dma(conn, "DMA-UTT-011", "2025-12-01T12:00:00Z")
    conn.execute("INSERT INTO dma_metrics (dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, data_quality_flags, source)"
                 " VALUES ('DMA-UTT-011', '2025-12-20T00:00:00Z', 9999, 999, 9999, 'ok', 'edge')")
    after = temporal.assess_dma(conn, "DMA-UTT-011", "2025-12-01T12:00:00Z")
    assert (after["pattern"], after["score"]) == (before["pattern"], before["score"])
    assert after["details"]["latest_ts"] <= "2025-12-01T12:00:00Z"            # the future row is never the "latest"
    # a row dated exactly at the clock IS used (ts <= as_of)
    conn.execute("INSERT INTO dma_metrics (dma_id, ts, metered_consumption_kl, night_flow_kl_h, inflow_kl, data_quality_flags, source)"
                 " VALUES ('DMA-UTT-011', '2025-12-01T12:00:00Z', 400, 10, 410, 'ok', 'edge')")
    assert temporal.assess_dma(conn, "DMA-UTT-011", "2025-12-01T12:00:00Z")["details"]["latest_ts"] == "2025-12-01T12:00:00Z"
