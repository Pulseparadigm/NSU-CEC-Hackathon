"""Tuning harness tests (small run: 14 simulated cases, 2 of each kind)."""
import pathlib
from contextlib import ExitStack
from types import SimpleNamespace

import pytest

from app.fusion import policy, tuning
from app.ingest.simulate import make_cases


@pytest.fixture(scope="module")
def prepared():
    cases = make_cases(n=14, seed=7)
    with ExitStack() as stack:
        yield tuning.prepare(cases, stack)


def case_of(kind):
    exp = make_cases(n=7, seed=7)
    return next(c for c in exp if c.kind == kind)


def item(pattern, job=None, actionable=True, conf=0.8, review=False, prio=0.5):
    return {"pattern": pattern, "next_step": {"job": job}, "actionable": actionable, "confidence": conf,
            "review_required": review, "priority": prio}


# ---------------------------------------------------------------- overrides
def test_overrides_change_a_constant_and_restore_it():
    before = policy.REPORT_SPIKE_SCORE
    with tuning.overrides({"REPORT_SPIKE_SCORE": 0.9}):
        assert policy.REPORT_SPIKE_SCORE == 0.9
    assert policy.REPORT_SPIKE_SCORE == before


def test_overrides_restore_dict_constants_even_after_an_error():
    before = dict(policy.EVIDENCE_WEIGHTS)
    with pytest.raises(RuntimeError):
        with tuning.overrides({"EVIDENCE_WEIGHTS": {"temporal": 0.1, "hydraulic": 0.1, "reports": 0.1}}):
            assert policy.EVIDENCE_WEIGHTS["temporal"] == 0.1
            raise RuntimeError("boom")
    assert policy.EVIDENCE_WEIGHTS == before


def test_overrides_refuse_unknown_or_safety_constants():
    with pytest.raises(ValueError):
        tuning.overrides({"REVIEW_BELOW": 0.1}).__enter__()
    with pytest.raises(ValueError):
        tuning.overrides({"NOT_A_CONSTANT": 1}).__enter__()


# ---------------------------------------------------------------- judging (documented rules)
def test_a_suggested_acoustic_survey_is_right_for_a_leak():
    r = tuning.judge(case_of("leak"), item("suspected_physical_loss", "acoustic_survey"))
    assert r["ok"] and not r["missed_leak"] and not r["false_alarm"]


def test_a_leak_that_is_not_actionable_is_a_missed_leak():
    r = tuning.judge(case_of("leak"), item("suspected_physical_loss", "acoustic_survey", actionable=False))
    assert r["missed_leak"] and not r["ok"]


def test_an_acoustic_survey_for_a_billing_artifact_is_a_false_alarm():
    r = tuning.judge(case_of("billing_artifact"), item("suspected_physical_loss", "acoustic_survey"))
    assert r["false_alarm"] and not r["pattern_ok"] and not r["ok"]


def test_a_report_flood_needs_review_and_at_most_0_6_confidence():
    good = tuning.judge(case_of("report_flood"), item("report_driven_suspicion", "field_verification", conf=0.55, review=True))
    assert good["ok"] and good["pattern"] == "report_cluster_unverified"
    over = tuning.judge(case_of("report_flood"), item("report_driven_suspicion", "field_verification", conf=0.64, review=True))
    assert over["over_certain"] and not over["ok"]
    no_review = tuning.judge(case_of("report_flood"), item("report_driven_suspicion", "field_verification", conf=0.5, review=False))
    assert not no_review["review_ok"]


def test_a_quiet_day_expects_no_crew():
    assert tuning.judge(case_of("normal"), item("normal"))["ok"]
    assert tuning.judge(case_of("normal"), item("normal", "acoustic_survey"))["false_alarm"]


def test_a_stale_leak_needs_review_and_a_capped_confidence():
    assert tuning.judge(case_of("leak_stale"), item("suspected_physical_loss", "acoustic_survey", conf=0.5, review=True))["ok"]
    assert not tuning.judge(case_of("leak_stale"), item("suspected_physical_loss", "acoustic_survey", conf=0.7, review=True))["ok"]


# ---------------------------------------------------------------- running on real simulated cases
def test_every_kind_is_covered_and_evaluation_is_reproducible(prepared):
    assert {p.case.kind for p in prepared} == {"leak", "billing_artifact", "demand_surge", "multi_cause", "report_flood",
                                               "leak_stale", "normal"}
    a, b = tuning.evaluate(prepared), tuning.evaluate(prepared)
    assert a == b and len(a) == 14


def test_evaluation_never_leaves_the_constants_changed(prepared):
    before = (dict(policy.EVIDENCE_WEIGHTS), policy.ACTION_MIN_PRIORITY, policy.REPORT_SPIKE_SCORE)
    tuning.evaluate(prepared, {"ACTION_MIN_PRIORITY": 0.5, "EVIDENCE_WEIGHTS": {"temporal": 0.9, "hydraulic": 0.05, "reports": 0.05}})
    assert (dict(policy.EVIDENCE_WEIGHTS), policy.ACTION_MIN_PRIORITY, policy.REPORT_SPIKE_SCORE) == before


def test_a_very_high_watch_threshold_makes_the_policy_miss_leaks(prepared):
    base = tuning.summarize(tuning.evaluate(prepared))
    strict = tuning.summarize(tuning.evaluate(prepared, {"ACTION_MIN_PRIORITY": 0.9}))
    assert base["missed_leak_rate"] == 0.0 and strict["missed_leak_rate"] > 0.5


def test_the_current_settings_are_good_on_the_small_run(prepared):
    s = tuning.summarize(tuning.evaluate(prepared))
    assert s["ok"] >= 0.85 and s["false_alarm_rate"] == 0.0 and s["missed_leak_rate"] == 0.0


def test_summary_and_per_kind_counts_are_consistent(prepared):
    res = tuning.evaluate(prepared)
    kinds = tuning.by_kind(res)
    assert sum(n for _, n in kinds.values()) == len(res) and sum(ok for ok, _ in kinds.values()) == sum(r["ok"] for r in res)


def test_calibration_bins_cover_every_decision(prepared):
    res = tuning.evaluate(prepared)
    rows = tuning.calibration(res)
    assert sum(r["n"] for r in rows) == len(res)
    assert 0.0 <= tuning.expected_calibration_error(res) <= 1.0


def test_the_fallback_weights_are_a_real_setting(prepared):
    p = next(x for x in prepared if x.case.kind == "leak")
    a = policy._fallback_priority(p.conn, "DMA-GUL-014", p.case.as_of)
    with tuning.overrides({"FALLBACK_WEIGHTS": (0.0, 1.0)}):
        b = policy._fallback_priority(p.conn, "DMA-GUL-014", p.case.as_of)
    assert a != b and policy.FALLBACK_WEIGHTS == (0.7, 0.3)


# ---------------------------------------------------------------- safety
def test_the_harness_never_reads_ground_truth_and_the_labels_stay_in_python(prepared):
    for f in (pathlib.Path("app/fusion/tuning.py"), pathlib.Path("scripts/tune_fusion.py")):
        text = f.read_text(encoding="utf-8").lower()
        assert "ground_truth" not in text and "validation_labels" not in text, f
    p = prepared[0]
    assert p.conn.execute("SELECT COUNT(*) FROM validation_labels WHERE source LIKE 'simulated%'").fetchone()[0] == 0


# ---------------------------------------------------------------- the candidate cap and the adoption rule
def test_the_report_only_cap_is_on_at_0_6_and_only_caps_reports_only_decisions(prepared):
    assert policy.REPORT_ONLY_CAP == 0.6
    for p in prepared:
        uncapped = tuning.decide(p, {"REPORT_ONLY_CAP": None})
        capped = tuning.decide(p)
        if uncapped["pattern"] == "report_driven_suspicion":
            assert capped["confidence"] <= 0.6 and capped["confidence"] <= uncapped["confidence"] + 1e-9
        else:
            assert capped["confidence"] == uncapped["confidence"]
    assert policy.REPORT_ONLY_CAP == 0.6


def test_conflict_penalty_can_be_overridden_for_an_experiment_and_is_restored(prepared):
    before = policy.CONFLICT_PENALTY
    flood = next(p for p in prepared if tuning.decide(p)["pattern"] == "report_driven_suspicion")
    assert tuning.decide(flood, {"CONFLICT_PENALTY": 0.4})["confidence"] < tuning.decide(flood)["confidence"]
    assert policy.CONFLICT_PENALTY == before


def _s(ok, missed=0.0, false=0.0, over=0):
    return {"ok": ok, "missed_leak_rate": missed, "false_alarm_rate": false, "over_certain": over}


def test_adoption_rule_needs_a_holdout_gain_and_no_worse_safety():
    from scripts.tune_fusion import meets
    bt, bh = _s(0.96, over=5), _s(0.97, over=2)
    assert meets(bt, bh, _s(0.98, over=0), _s(0.99, over=0))                      # discrete option: better, safer
    assert not meets(bt, bh, _s(0.96, over=5), _s(0.975, over=2))                  # +0.5 points on held-out: noise
    assert not meets(bt, bh, _s(0.99), _s(0.99, missed=0.02))                      # a missed leak appears
    assert not meets(bt, bh, _s(0.95), _s(0.99))                                   # worse on the tuning half
    assert not meets(bt, bh, _s(0.99, over=9), _s(0.99, over=2))                   # more over-certain decisions


def test_adoption_rule_rejects_a_value_on_a_cliff_or_an_edge():
    from scripts.tune_fusion import meets
    bt, bh = _s(0.96), _s(0.97)
    good, cliff = _s(0.98), _s(0.98)
    assert meets(bt, bh, good, _s(0.99), neighbours_h=[0.985, 0.99])               # flat neighbourhood
    assert not meets(bt, bh, cliff, _s(0.99), neighbours_h=[0.80, 0.99])           # a cliff next door
    assert not meets(bt, bh, good, _s(0.99), neighbours_h=[0.99])                  # an edge (one neighbour only)
