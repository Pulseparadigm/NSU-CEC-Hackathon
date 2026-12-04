"""Report history (normal report rate for Role 3) and simulated cases for fusion tuning."""
import pytest

from app.ingest import connect, rebuild
from app.ingest.report_history import build_report_history, normal_report_rate, normal_report_rates
from app.ingest.simulate import EXPECTED, KINDS, case_db, make_cases, split
from app.roles import hydraulic, temporal


@pytest.fixture(scope="module")
def conn():
    c = connect(":memory:")
    rebuild(c)
    return c


def q(conn, sql, *a):
    return conn.execute(sql, a).fetchall()


def test_report_history_kept_out_of_live_reports(conn):
    assert q(conn, "SELECT COUNT(*) FROM reports")[0][0] == 5           # only the Data_Pack reports
    n = q(conn, "SELECT COUNT(*) FROM report_history")[0][0]
    assert 400 < n < 900
    assert q(conn, "SELECT MAX(ts) FROM report_history")[0][0] < "2025-11-28"  # outside Role 3's 24 h window


def test_report_history_is_deterministic_and_valid(conn):
    a, _ = build_report_history(conn)
    b, _ = build_report_history(conn)
    assert a == b
    assert q(conn, "SELECT COUNT(DISTINCT language) FROM report_history")[0][0] >= 2


def test_normal_rate_scales_with_population(conn):
    rates = normal_report_rates(conn)
    assert set(rates) == {r[0] for r in q(conn, "SELECT dma_id FROM dma_master")}
    assert all(1 / 48 <= r <= 0.5 for r in rates.values())
    assert rates["DMA-MDP-019"] > rates["DMA-MOT-012"]  # 61 000 people vs 12 000


def test_clusters_do_not_inflate_normal_rate(conn):
    burst_day = q(conn, "SELECT COUNT(*) FROM report_history WHERE dma_id='DMA-UTT-011' AND ts LIKE '2025-11-20%'")[0][0]
    assert burst_day >= 7
    assert normal_report_rate(conn, "DMA-UTT-011") * 24 < burst_day / 2
    tags = {r[0] for r in q(conn, "SELECT tag FROM validation_labels WHERE source='generated_reports'")}
    assert tags == {"report_cluster_corroborated", "report_cluster_unverified"}


def test_empty_history_falls_back_to_default():
    c = connect(":memory:")
    assert normal_report_rate(c, "DMA-GUL-014") == pytest.approx(1 / 6)


def test_cases_are_reproducible_and_balanced():
    a, b = make_cases(21, seed=3), make_cases(21, seed=3)
    assert [(x.kind, x.dma_id, x.metrics) for x in a] == [(x.kind, x.dma_id, x.metrics) for x in b]
    assert {c.kind for c in a} == set(KINDS) and all(c.expected == EXPECTED[c.kind] for c in a)
    tune, hold = split(make_cases(70))
    assert len(tune) == 49 and len(hold) == 21 and not {c.case_id for c in tune} & {c.case_id for c in hold}


def test_case_db_is_isolated_and_has_no_labels():
    cases = make_cases(14, seed=5)
    flood = next(c for c in cases if c.kind == "report_flood")
    with case_db(flood) as c:
        assert q(c, "SELECT COUNT(*) FROM reports WHERE source LIKE 'simulated_%'")[0][0] == len(flood.reports)
        assert q(c, "SELECT COUNT(*) FROM validation_labels WHERE source LIKE 'simulated%'")[0][0] == 0
        assert q(c, "SELECT value FROM app_state WHERE key='as_of'")[0][0] == flood.as_of
    with case_db(cases[0]) as c:  # a second case starts from the clean baseline again
        assert q(c, "SELECT COUNT(*) FROM reports WHERE source LIKE 'simulated_%'")[0][0] == len(cases[0].reports)


def test_role1_on_simulated_cases():
    """Role 1 gets almost every simulated case right (report floods are 'normal' for Role 1)."""
    want = {"leak": {"suspected_physical_loss"}, "billing_artifact": {"billing_artifact"}, "demand_surge": {"demand_surge"},
            "multi_cause": {"suspected_loss_with_demand_surge"}, "report_flood": {"normal", "watch"},
            "leak_stale": {"suspected_physical_loss"}, "normal": {"normal", "watch"}}
    cases = make_cases(70, seed=7)
    right = 0
    for case in cases:
        with case_db(case) as c:
            t = temporal.assess_dma(c, case.dma_id, case.as_of)
            right += t["pattern"] in want[case.kind]
            if case.kind == "leak_stale":
                assert t["confidence"] <= 0.5
                assert hydraulic.assess_dma(c, case.dma_id, case.as_of)["freshness"] in ("stale", "offline")
    assert right >= 0.95 * len(cases)


def test_generated_language_labels_match_script():
    """bn = Bangla script, mixed = Banglish (Latin letters + Bangla words), en = English."""
    import re
    from app.ingest.simulate import make_cases
    bangla = re.compile("[ঀ-৿]")
    conn = connect(":memory:")
    rebuild(conn)
    rows = [(r["language"], r["text"]) for r in conn.execute("SELECT language, text FROM report_history")]
    rows += [(r["language"], r["text"]) for c in make_cases(n=28) for r in c.reports]
    for lang, text in rows:
        assert (lang == "bn") == bool(bangla.search(text)), (lang, text)
        if lang == "en":
            assert not re.search(r"\b(pani|kom|nai|ashe|khub|sokal)\b", text), text
    assert {"bn", "mixed", "en"} <= {lang for lang, _ in rows}


def test_bangla_place_endings():
    from app.ingest.report_history import bn_locative
    assert bn_locative("ধানমন্ডি") == "ধানমন্ডিতে"
    assert bn_locative("পল্লবী") == "পল্লবীতে"
    assert bn_locative("মতিঝিল") == "মতিঝিলে"
    assert bn_locative("জনসন রোড") == "জনসন রোডে"
    assert bn_locative("ধানমন্ডি ২৭") == "ধানমন্ডি ২৭-এ"
    assert bn_locative("ঢাকা") == "ঢাকায়"
    conn = connect(":memory:")
    rebuild(conn)
    assert not conn.execute("SELECT COUNT(*) FROM report_history WHERE text LIKE '% এ %'").fetchone()[0]
