"""Role 4 (impact ranker) and crew scheduling tests."""
import pathlib

import pytest

from app.ingest import connect, rebuild
from app.ranking import crews, impact
from app.roles import temporal

GUL, DHN, MDP7, MDP19, JTR = "DMA-GUL-014", "DMA-DHN-003", "DMA-MDP-007", "DMA-MDP-019", "DMA-JTR-002"


@pytest.fixture(scope="module")
def world():
    c = connect(":memory:")
    rebuild(c, scenarios=["A", "B"])          # A: JTR billing artifact; B: report flood in DHN
    out = {o["dma_id"]: o for o in impact.run(c)}
    yield c, out
    c.close()


@pytest.fixture()
def fresh():
    c = connect(":memory:")
    rebuild(c)
    yield c
    c.close()


# ---------------------------------------------------------------- factors and score
def test_output_matches_the_team_role_shape(world):
    _, out = world
    for o in out.values():
        assert {"dma_id", "role", "version", "as_of", "score", "evidence", "freshness", "confidence",
                "details"} <= set(o)
        assert o["role"] == "impact" and 0.0 <= o["score"] <= 1.0 and 0.0 <= o["confidence"] <= 1.0
        assert all("code" in e and "text" in e for e in o["evidence"])


def test_every_factor_is_between_0_and_1_and_score_is_their_weighted_sum(world):
    _, out = world
    for o in out.values():
        f = o["details"]["factors"]
        assert set(f) == {"impact", "urgency", "size"} and all(0.0 <= v <= 1.0 for v in f.values())
        expected = sum(impact.FACTOR_WEIGHTS[k] * v for k, v in f.items())
        assert o["score"] == pytest.approx(expected, abs=0.002)


def test_factor_weights_are_equal_and_live_in_one_place():
    assert sum(impact.FACTOR_WEIGHTS.values()) == pytest.approx(1.0)
    assert len(set(round(w, 6) for w in impact.FACTOR_WEIGHTS.values())) == 1


def test_changing_the_weights_changes_the_score(world, monkeypatch):
    c, out = world
    monkeypatch.setitem(impact.FACTOR_WEIGHTS, "size", 0.0)
    monkeypatch.setitem(impact.FACTOR_WEIGHTS, "impact", 2 / 3)
    again = {o["dma_id"]: o for o in impact.run(c)}
    assert again[MDP7]["score"] != out[MDP7]["score"]


# ---------------------------------------------------------------- critical sites (confirmed weights, 400 m)
def test_site_weights_are_confirmed_values():
    assert impact.SITE_WEIGHTS == {"hospital": 1.0, "clinic": 0.8, "school": 0.5} and impact.SITE_RADIUS_M == 400


def test_gul_has_clinic_and_school_and_the_score_is_capped_at_1(world):
    d = world[1][GUL]["details"]
    assert {s["type"] for s in d["sites"]} == {"clinic", "school"} and d["sites_score"] == 1.0


def test_jtr_hospital_counts_with_weight_1(world):
    d = world[1][JTR]["details"]
    assert [s["type"] for s in d["sites"]] == ["hospital"] and d["sites_score"] == 1.0


def test_site_beyond_400_m_is_not_counted(fresh):
    row = dict(fresh.execute("SELECT * FROM critical_sites WHERE site_id = 'SITE-003'").fetchone())
    row.update(site_id="SITE-FAR", lat=row["lat"] + 0.01)          # about 1.1 km further north, same DMA
    fresh.execute(f"INSERT INTO critical_sites ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    fresh.commit()
    d = {o["dma_id"]: o for o in impact.run(fresh)}[DHN]["details"]
    assert [s["site_id"] for s in d["sites"]] == ["SITE-003"]


def test_population_is_scaled_across_dmas(world):
    d = world[1][MDP19]["details"]
    assert d["population_score"] == 1.0                      # the largest DMA
    assert world[1][GUL]["details"]["population_score"] == pytest.approx(42000 / 61000, abs=0.001)


# ---------------------------------------------------------------- NRW band (+/- 30 %)
def test_nrw_band_is_excess_loss_plus_minus_30_percent(world):
    c, out = world
    excess = {o["dma_id"]: o for o in temporal.run(c)}[GUL]["details"]["excess_loss_kl_day"]
    low, high = out[GUL]["details"]["nrw_band_kl_day"]
    assert low == pytest.approx(excess * 0.7, abs=0.1) and high == pytest.approx(excess * 1.3, abs=0.1)
    assert low < high


def test_band_is_never_a_single_number_and_wording_is_safe(world):
    ev = [e for e in world[1][MDP7]["evidence"] if e["code"] == "nrw_band"][0]["text"]
    assert "band" in ev and "needs verification" in ev and "Suspected" in ev


def test_billing_artifact_counts_no_physical_loss(world):
    o = world[1][JTR]
    assert o["details"]["factors"]["size"] == 0.0 and o["details"]["nrw_band_kl_day"] is None
    assert "artifact_no_loss" in [e["code"] for e in o["evidence"]]


def test_dma_with_no_loss_pattern_has_no_band(world):
    assert world[1][DHN]["details"]["nrw_band_kl_day"] is None and world[1][MDP19]["details"]["factors"]["size"] == 0.0


# ---------------------------------------------------------------- ranking sense and next steps
def test_leak_dmas_rank_above_artifact_and_report_only_dmas(world):
    out = world[1]
    assert out[MDP7]["score"] > out[JTR]["score"] > 0
    assert out[GUL]["score"] > out[DHN]["score"]


@pytest.mark.parametrize("dma,job", [(GUL, "acoustic_survey"), (MDP7, "acoustic_survey"), (JTR, "meter_audit"),
                                     (DHN, "field_verification"), (MDP19, None)])
def test_next_step_by_pattern(world, dma, job):
    assert world[1][dma]["details"]["job"] == job


def test_next_step_always_says_a_person_decides(world):
    for o in world[1].values():
        for e in o["evidence"]:
            if e["code"] == "next_step":
                assert "A person decides" in e["text"]


def test_missing_role_outputs_do_not_crash(fresh):
    row = fresh.execute("SELECT population_est FROM dma_master WHERE dma_id = ?", (GUL,)).fetchone()
    o = impact.assess_dma(fresh, GUL, None, None, None, "2025-12-01T18:00:00Z", float(row[0]))
    codes = [e["code"] for e in o["evidence"]]
    assert "no_role1" in codes and "no_role2" in codes and o["confidence"] == 0.5 and o["details"]["job"] is None


# ---------------------------------------------------------------- crews and scheduling
def test_only_crew_n1_is_usable_in_the_evening(world):
    c, out = world
    cs = {x["crew_id"]: x for x in crews.crews_on_shift(c, out[GUL]["as_of"])}
    assert [k for k, v in cs.items() if v["usable"]] == ["CREW-N1"]
    assert "busy" in cs["CREW-N2"]["unusable_reason"]


def _cands(*items):
    return [{"dma_id": d, "job": j, "priority": p} for d, j, p in items]


def test_two_job_limit_top_priority_first_and_the_rest_wait(world):
    c, out = world
    res = crews.schedule(_cands((GUL, "acoustic_survey", 0.8), (MDP7, "acoustic_survey", 0.9),
                                (DHN, "field_verification", 0.4)), crews.crews_on_shift(c, out[GUL]["as_of"]))
    assert [a["dma_id"] for a in res["assigned"]] == [MDP7, GUL]
    assert [a["slot"] for a in res["assigned"]] == [1, 2]
    assert [w["dma_id"] for w in res["waiting"]] == [DHN] and "full" in res["waiting"][0]["reason"]


def test_meter_audit_waits_when_no_meter_crew_is_on_shift(world):
    c, out = world
    res = crews.schedule(_cands((JTR, "meter_audit", 0.5)), crews.crews_on_shift(c, out[GUL]["as_of"]))
    assert not res["assigned"] and "no meter audit crew on shift" in res["waiting"][0]["reason"]


def test_verification_can_use_a_free_acoustic_crew(world):
    c, out = world
    res = crews.schedule(_cands((DHN, "field_verification", 0.4)), crews.crews_on_shift(c, out[GUL]["as_of"]))
    assert res["assigned"][0]["crew_id"] == "CREW-N1"


def test_every_suggestion_needs_human_confirmation(world):
    c, out = world
    res = crews.schedule(_cands((GUL, "acoustic_survey", 0.8), (MDP7, "acoustic_survey", 0.9)),
                         crews.crews_on_shift(c, out[GUL]["as_of"]))
    assert res["assigned"] and all(a["requires_human_confirmation"] for a in res["assigned"])


def test_no_crews_means_everything_waits_and_no_job_is_skipped_silently(world):
    res = crews.schedule(_cands((GUL, "acoustic_survey", 0.8)), [])
    assert not res["assigned"] and len(res["waiting"]) == 1


def test_jobs_without_a_job_type_are_not_scheduled(world):
    c, out = world
    res = crews.schedule([{"dma_id": MDP19, "job": None, "priority": 0.9}], crews.crews_on_shift(c, out[GUL]["as_of"]))
    assert not res["assigned"] and not res["waiting"]


# ---------------------------------------------------------------- safety
def test_no_ground_truth_and_safe_wording_in_ranking_code():
    for f in pathlib.Path("app/ranking").glob("*.py"):
        text = f.read_text(encoding="utf-8").lower()
        assert "ground_truth" not in text and "validation_labels" not in text, f
        for banned in ("theft", "illegal", "culprit"):
            assert banned not in text, (f, banned)
