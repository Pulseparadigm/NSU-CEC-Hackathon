"""Rank freeze from the API's snapshots (agreed option b) and Role 3's real usual report rate (Member A's history)."""
import pytest
from conftest import item

from app.fusion import explain, policy
from app.ingest import connect, rebuild
from app.ingest.report_history import normal_report_rate
from app.roles.reports import role3

GUL, DHN, MDP7 = "DMA-GUL-014", "DMA-DHN-003", "DMA-MDP-007"
TAKEN = "2025-12-01T16:14:00Z"


def build(scenarios=(), snaps=None, history=True):
    c = connect(":memory:")
    rebuild(c, scenarios=list(scenarios), history=history)
    for dma, pr in (snaps or {}).items():
        c.execute("INSERT INTO rank_snapshot (dma_id, priority_score, rank, as_of) VALUES (?, ?, 1, ?)", (dma, pr, TAKEN))
    c.commit()
    return c


def by(res):
    return {i["dma_id"]: i for i in res["queue"] + res["closed"]}


# ---------------------------------------------------------------- rank freeze from snapshots
def test_a_stale_or_offline_dma_keeps_its_snapshot_priority():
    c = build(("C",), {GUL: 0.9, MDP7: 0.8, DHN: 0.7})
    res = policy.run(c)
    it = by(res)
    assert it[GUL]["priority"] == 0.9 and it[MDP7]["priority"] == 0.8
    assert "rank_held_from_snapshot" in it[GUL]["rules_fired"] and "rank_held_from_snapshot" in it[MDP7]["rules_fired"]
    assert it[GUL]["rank_frozen_at"] == "2025-12-01T14:32:00Z" and it[MDP7]["rank_frozen_at"] == "2025-12-01T10:05:00Z"
    assert [i["dma_id"] for i in res["queue"][:2]] == [GUL, MDP7]
    c.close()


def test_a_live_dma_ignores_its_snapshot():
    c = build(("C",), {DHN: 0.7})
    d = by(policy.run(c))[DHN]
    assert d["priority"] != 0.7 and "rank_held_from_snapshot" not in d["rules_fired"]
    c.close()


def test_without_a_snapshot_the_computed_value_is_used():
    c = build(("C",))
    g = by(policy.run(c))[GUL]
    assert g["priority"] == pytest.approx(0.6304, abs=0.001) and "rank_held_from_snapshot" not in g["rules_fired"]
    assert g["rank_frozen_at"] == "2025-12-01T14:32:00Z"          # the flag-and-cap version still applies
    c.close()


def test_a_snapshot_never_keeps_a_closed_case_alive():
    c = build(("C", "E"), {GUL: 0.9})                              # GUL: stale feed AND repaired
    res = policy.run(c)
    g = by(res)[GUL]
    assert g["pattern"] == "resolved" and g["active"] is False and g["priority"] == 0.0
    assert GUL not in [i["dma_id"] for i in res["queue"]]
    c.close()


def test_a_live_dma_is_not_frozen_even_with_a_snapshot():
    c = build((), {GUL: 0.2})
    assert by(policy.run(c))[GUL]["priority"] == pytest.approx(0.6304, abs=0.001)
    c.close()


def test_the_fallback_ranker_does_not_use_snapshots():
    c = build(("C",), {GUL: 0.9})
    g = by(policy.run(c, disabled_roles=("temporal",)))[GUL]
    assert g["fallback_used"] and "rank_held_from_snapshot" not in g["rules_fired"]
    c.close()


def test_a_database_without_the_snapshot_table_still_works():
    c = build(("C",))
    c.execute("DROP TABLE rank_snapshot")
    assert by(policy.run(c))[GUL]["priority"] == pytest.approx(0.6304, abs=0.001)
    c.close()


def test_the_explanation_says_the_rank_is_held_and_quotes_the_stored_values():
    c = build(("C",), {GUL: 0.9})
    g = by(policy.run(c))[GUL]
    text = explain.explanation_en(g)
    assert "held at its last live value (0.90" in text and TAKEN in text and "capped at 0.6" in text
    assert any("Rank held" in cv for cv in g["caveats"])
    c.close()


# ---------------------------------------------------------------- the real thing, through the API
def test_api_rank_stays_frozen_while_the_feed_is_offline(client):
    mdp_live = item(client.get("/queue").json(), MDP7)["priority_score"]       # live at startup -> snapshot written
    client.post("/scenarios/C/replay")
    q1 = client.get("/queue").json()
    assert item(q1, MDP7)["rank_frozen_at"] == "2025-12-01T10:05:00Z" and item(q1, MDP7)["priority_score"] == mdp_live
    client.post("/scenarios/D/replay")                                        # raises MDP-007's computed value
    m = item(client.get("/queue").json(), MDP7)
    assert m["priority_score"] == mdp_live, "an offline DMA must keep its last live priority"
    assert m["freshness"] == "offline" and m["confidence"] <= 0.35 and m["review_required"]
    assert any("Rank held" in cv for cv in m["caveats"])


# ---------------------------------------------------------------- Role 3 uses the real usual report rate
def test_burst_compares_with_the_usual_rate_from_the_report_history():
    c = build(("B",))
    d = {o["dma_id"]: o for o in role3.run(c)}[DHN]["details"]["burst"]
    usual = normal_report_rate(c, DHN)
    assert d["rate_source"] == "history" and d["normal_rate_per_hour"] == pytest.approx(usual, abs=0.0001)
    assert d["rate_vs_normal"] == pytest.approx(d["rate_per_hour"] / usual, rel=0.01)
    ev = [e for e in {o["dma_id"]: o for o in role3.run(c)}[DHN]["evidence"] if e["code"] == "report_burst"][0]["text"]
    assert "usual rate" in ev and "generated report history" in ev
    c.close()


def test_rates_differ_per_dma():
    c = build(())
    assert len({round(normal_report_rate(c, d), 4) for d in (GUL, DHN, "DMA-JTR-002")}) > 1
    c.close()


def test_without_history_the_default_rate_is_used_and_labelled():
    c = build(("B",))
    c.execute("DELETE FROM report_history")
    c.commit()
    b = {o["dma_id"]: o for o in role3.run(c)}[DHN]["details"]["burst"]
    assert b["rate_source"] == "default" and b["normal_rate_per_hour"] == pytest.approx(1 / 6, abs=0.001)
    ev = [e for e in {o["dma_id"]: o for o in role3.run(c)}[DHN]["evidence"] if e["code"] == "report_burst"][0]["text"]
    assert "default value" in ev and "generated report history" not in ev
    c.close()
