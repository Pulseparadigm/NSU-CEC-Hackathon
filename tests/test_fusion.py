"""Fusion policy tests: scenarios A-E, role failures, safety rules."""
import pathlib
from functools import lru_cache

import pytest

from app.fusion import policy
from app.ingest import connect, rebuild

GUL, DHN, MDP7, JTR, MDP19 = "DMA-GUL-014", "DMA-DHN-003", "DMA-MDP-007", "DMA-JTR-002", "DMA-MDP-019"


@lru_cache(maxsize=None)
def world(scenarios=(), disabled=()):
    conn = connect(":memory:")
    rebuild(conn, scenarios=list(scenarios))
    res = policy.run(conn, disabled_roles=disabled)
    conn.close()
    items = {i["dma_id"]: i for i in res["queue"] + res["closed"]}
    return res, items


# ---------------------------------------------------------------- shape and safety
def test_every_item_has_the_decision_fields():
    res, items = world()
    need = {"priority", "evidence_score", "consequence", "confidence", "review_required", "pattern", "narrative",
            "next_step", "caveats", "alternatives", "roles_used", "roles_missing", "rules_fired", "evidence",
            "human_decides", "policy_version", "as_of", "auto_dispatch", "rank_frozen_at", "fallback_used"}
    assert len(items) == 8
    for i in items.values():
        assert need <= set(i) and i["policy_version"] == "fusion_v1" and 0.0 <= i["confidence"] <= 1.0
        assert i["human_decides"] and i["auto_dispatch"] is False
    assert res["policy_version"] == "fusion_v1" and res["auto_dispatch"] is False


def test_queue_is_ranked_highest_priority_first():
    res, _ = world()
    pr = [i["priority"] for i in res["queue"]]
    assert pr == sorted(pr, reverse=True) and [i["rank"] for i in res["queue"]] == list(range(1, len(pr) + 1))


def test_priority_follows_the_confirmed_formula():
    _, items = world()
    a, b = policy.CONSEQUENCE_MIX
    for i in items.values():
        assert i["priority"] == pytest.approx(i["evidence_score"] * (a + b * i["consequence"]), abs=0.001)


def test_nothing_is_ever_dispatched_automatically():
    for sc in ((), ("A",), ("B",), ("C",), ("D",), ("E",)):
        res, _ = world(sc)
        assert res["auto_dispatch"] is False
        assert all(a["requires_human_confirmation"] for a in res["schedule"]["assigned"])


def test_baseline_ranks_the_two_suspected_leaks_first():
    res, items = world()
    assert [i["dma_id"] for i in res["queue"][:2]] == [GUL, MDP7]
    assert items[GUL]["next_step"]["job"] == "acoustic_survey" and "loss_corroborated" in items[GUL]["rules_fired"]
    assert items[MDP19]["priority"] < policy.ACTION_MIN_PRIORITY      # a quiet DMA with many people stays low


def test_constants_live_in_one_place(monkeypatch):
    base = world()[1][GUL]["priority"]
    conn = connect(":memory:")
    rebuild(conn)
    monkeypatch.setitem(policy.EVIDENCE_WEIGHTS, "temporal", 0.2)
    again = {i["dma_id"]: i for i in policy.run(conn)["queue"]}
    conn.close()
    assert again[GUL]["priority"] != base


# ---------------------------------------------------------------- scenario A: billing artifact
def test_scenario_a_artifact_is_not_a_leak():
    res, items = world(("A",))
    j = items[JTR]
    assert j["pattern"] == "billing_artifact" and "billing_artifact_suppresses_leak" in j["rules_fired"]
    assert j["next_step"]["job"] == "meter_audit" and j["actionable"]
    assert any(a["option"] == "physical leak" and a["status"] == "not supported" for a in j["alternatives"])
    assert any("false positive" in c for c in j["caveats"])
    assert j["priority"] < items[GUL]["priority"]
    waiting = [w for w in res["schedule"]["waiting"] if w["dma_id"] == JTR]
    assert waiting and "meter audit crew" in waiting[0]["reason"]


# ---------------------------------------------------------------- scenario B: report flood, flat metrics
def test_scenario_b_is_verification_first_and_not_over_certain():
    res, items = world(("B",))
    d = items[DHN]
    assert d["pattern"] == "report_driven_suspicion" and d["next_step"]["job"] == "field_verification"
    assert "reports_without_hydraulic_support_verify_first" in d["rules_fired"]
    assert d["review_required"] and d["confidence"] < 0.7
    assert any("viral" in a["option"] for a in d["alternatives"])
    assert any("not proof" in c for c in d["caveats"])
    assert d["evidence_score"] == pytest.approx(0.5 * d["roles"]["reports"]["score"], abs=0.001)   # hydraulic not raised
    assert d["priority"] < items[GUL]["priority"] and d["priority"] < items[MDP7]["priority"]


def test_scenario_b_confidence_is_capped_at_0_6_and_says_why():
    _, items = world(("B",))
    d = items[DHN]
    assert d["confidence"] <= 0.6 and d["review_required"]
    assert any("only citizen reports" in c for c in d["caveats"])


def test_the_report_cap_does_not_apply_when_meters_show_a_real_leak():
    _, items = world(("B",))
    assert items[GUL]["pattern"] != "report_driven_suspicion" and items[GUL]["confidence"] > 0.6


def test_scenario_b_does_not_disturb_the_real_leaks():
    _, items = world(("B",))
    assert items[GUL]["pattern"] == "suspected_physical_loss" and not items[GUL]["review_required"]


# ---------------------------------------------------------------- scenario C: stale / offline pressure
def test_scenario_c_caps_confidence_and_freezes_with_timestamps():
    res, items = world(("C",))
    g, m, d = items[GUL], items[MDP7], items[DHN]
    assert g["confidence"] <= policy.STALE_CAP and g["rank_frozen_at"] == "2025-12-01T14:32:00Z"
    assert m["confidence"] <= policy.OFFLINE_CAP and m["rank_frozen_at"] == "2025-12-01T10:05:00Z"
    assert "pressure_feed_stale" in g["rules_fired"] and "pressure_feed_offline" in m["rules_fired"]
    assert g["review_required"] and m["review_required"]
    assert d["rank_frozen_at"] is None and not any(r.startswith("pressure_feed") for r in d["rules_fired"])


def test_scenario_c_never_shows_high_certainty_on_stale_data():
    res, _ = world(("C",))
    for i in res["queue"]:
        if i["rank_frozen_at"]:
            assert i["confidence"] <= policy.STALE_CAP


def test_scenario_c_shows_a_degraded_banner_with_the_times():
    res, _ = world(("C",))
    assert res["degraded"] and "14:32" in res["banner"] and "10:05" in res["banner"]
    assert "person must review" in res["banner"]
    assert all(a["review_required"] for a in res["schedule"]["assigned"])


def test_a_normal_run_has_no_banner():
    res, _ = world()
    assert not res["degraded"] and res["banner"] is None


# ---------------------------------------------------------------- scenario D: leak + demand surge
def test_scenario_d_has_a_multi_cause_narrative():
    _, items = world(("D",))
    m = items[MDP7]
    assert m["pattern"] == "suspected_loss_with_demand_surge" and "loss_with_demand_surge_multi_cause" in m["rules_fired"]
    assert [c["cause"] for c in m["causes"]] == ["suspected physical loss", "demand surge (heat)"]
    assert m["confidence"] <= policy.LOSS_AND_DEMAND_CAP
    assert "Two causes" in m["narrative"][0]


# ---------------------------------------------------------------- scenario E: closure
def test_scenario_e_closes_the_case_and_refreshes_the_rank():
    res, items = world(("E",))
    g = items[GUL]
    assert g["pattern"] == "resolved" and g["active"] is False and g["priority"] == 0.0
    assert "case_closed_metrics_normal" in g["rules_fired"] and "WO-8831" in g["narrative"][0]
    assert GUL not in [i["dma_id"] for i in res["queue"]]
    assert GUL not in [a["dma_id"] for a in res["schedule"]["assigned"]]
    assert [c["dma_id"] for c in res["closed"] if c["rank"] is None and c["pattern"] == "resolved"] == [GUL]
    assert items[MDP7]["active"] and res["queue"][0]["dma_id"] == MDP7


# ---------------------------------------------------------------- resilience: roles missing
@pytest.mark.parametrize("role", ["temporal", "hydraulic", "reports", "impact"])
def test_one_role_down_fuses_the_rest_and_names_the_gap(role):
    res, items = world(("B",), (role,))
    assert res["degraded"] and role in res["banner"] and res["roles_status"][role]["ok"] is False
    full = world(("B",))[1]
    for i in items.values():
        assert role in i["roles_missing"] and i["review_required"] and f"role_unavailable:{role}" in i["rules_fired"]
        # a missing role never raises confidence, except where it removes the very conflict that had lowered it
        if full[i["dma_id"]]["pattern"] != "report_driven_suspicion":
            assert i["confidence"] <= full[i["dma_id"]]["confidence"] + 0.0001


def test_temporal_down_uses_the_fallback_ranker_and_does_not_call_unknown_normal():
    _, items = world(("B",), ("temporal",))
    for i in items.values():
        assert i["fallback_used"] and i["review_required"] and i["pattern"] != "normal"
        assert any("Fallback ranker" in c for c in i["caveats"])
    assert items[MDP7]["pattern"] == "unknown"


def test_all_roles_down_still_returns_a_reviewable_queue():
    res, items = world(("B",), ("temporal", "hydraulic", "reports", "impact"))
    assert len(items) == 8 and all(i["review_required"] and i["confidence"] <= 0.3 for i in items.values())
    assert all(i["auto_dispatch"] is False for i in items.values())


def test_a_role_that_raises_an_error_does_not_take_the_platform_down(monkeypatch):
    def boom(conn, as_of, **_):
        raise RuntimeError("model service unavailable")
    monkeypatch.setitem(policy.ROLE_FUNCS, "reports", boom)
    conn = connect(":memory:")
    rebuild(conn, scenarios=["B"])
    res = policy.run(conn)
    conn.close()
    assert res["roles_status"]["reports"]["ok"] is False and "model service unavailable" in res["roles_status"]["reports"]["error"]
    assert res["queue"] and all("reports" in i["roles_missing"] for i in res["queue"])


# ---------------------------------------------------------------- safety
def test_wording_is_safe_and_ground_truth_is_never_used():
    for f in pathlib.Path("app/fusion").glob("*.py"):
        text = f.read_text(encoding="utf-8").lower()
        assert "validation_labels" not in text, f
        for banned in ("theft", "illegal", "culprit", "confirmed leak"):
            assert banned not in text, (f, banned)
        # the name may only appear where the adapter SKIPS the column or documents that it is skipped
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if "ground_truth" in line.lower():
                assert not any(k in line.lower() for k in ("select", "row[", ".get(", "where", "order by")), (f, n, line)
