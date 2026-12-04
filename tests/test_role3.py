"""Role 3 (citizen reports) tests: classification, dedup, issues, burst, location notes, output shape."""
import pathlib

import pytest

from app.ingest import connect, rebuild
from app.roles.reports import role3
from app.roles.reports.lexicon import classify

GUL, DHN = "DMA-GUL-014", "DMA-DHN-003"
UTT, MOT = "DMA-UTT-011", "DMA-MOT-012"   # no baseline reports: clean ground for isolated tests
AS_OF = "2025-12-01T18:00:00Z"


@pytest.fixture()
def conn():
    c = connect(":memory:")
    rebuild(c, history=False)
    yield c
    c.close()


@pytest.fixture()
def conn_b():
    c = connect(":memory:")
    rebuild(c, history=False, scenarios=["B"])
    yield c
    c.close()


def add(conn, rid, ts, text, channel="social", hint=GUL, lat=None, lon=None, dup=None, landmark=""):
    conn.execute(
        "INSERT INTO citizen_reports (report_id, ts, channel, text, language, landmark, dma_id_hint, lat, lon, "
        "duplicate_of, source, ingested_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, ts, channel, text, "en", landmark, hint, lat, lon, dup, "test", "2025-12-01T00:00:00Z"))
    conn.commit()


def out(conn, dma, as_of=AS_OF):
    return {o["dma_id"]: o for o in role3.run(conn, as_of=as_of)}[dma]


def codes(o):
    return [e["code"] for e in o["evidence"]]


# ---------------------------------------------------------------- classification (real report texts)
@pytest.mark.parametrize("text,subtype,kind", [
    ("মোহাম্মদপুর বেড়িবাধে পানির চাপ খুব কম", "low_pressure", "supply"),
    ("Low pressure near Beribadh WASA line", "low_pressure", "supply"),
    ("বেড়িবাধে পানি আসে না পুরো রাত", "no_water", "supply"),
    ("Mirpur 10 e shower e pani kom", "low_pressure", "supply"),
    ("Dhanmondi road e matro trickle", "low_pressure", "supply"),
    ("ধানমন্ডি ২৭-এ পানি নেই", "no_water", "supply"),
    ("Dhanmondi 27 no water", "no_water", "supply"),
    ("চাপ একদম কম", "low_pressure", "supply"),
    ("WASA line dry Dhanmondi 27", "no_water", "supply"),
    ("low pressure dhanmondi", "low_pressure", "supply"),
    ("help dhanmondi water", "vague", "supply"),
    ("ধানমন্ডি ২৭ জলাবদ্ধতা না পানি নেই", "mixed", "unclear"),     # waterlogging OR no water
    ("waterlogging on the road", "waterlogging", "unclear"),
    ("nice weather today", "no_keyword", "unclear"),
])
def test_classification(text, subtype, kind):
    c = classify(text)
    assert (c.subtype, c.kind) == (subtype, kind), text


@pytest.mark.parametrize("text", [
    "dry season is coming", "cut the cable please", "gone to the market", "no problem, thanks",
    "slow internet today", "weak mobile signal", "less traffic now", "বিদ্যুৎ নেই", "gas nai",
    "no electricity since evening", "internet kom speed", "রক্ত জমে গেছে", "water is dirty and smells",
])
def test_lexicon_false_positives_stay_unclear(text):
    assert classify(text).kind == "unclear", text


@pytest.mark.parametrize("text,subtype", [
    ("water cut since morning", "no_water"), ("tap dry", "no_water"), ("no supply in road 5", "no_water"),
    ("supply cut again", "no_water"), ("pani ashena", "no_water"), ("পাইনা পানি", "no_water"),
    ("weak pressure here", "low_pressure"), ("slow water supply", "low_pressure"),
    ("জলের চাপ কম", "low_pressure"), ("pani kam", "low_pressure"),
    ("পানি জমে আছে রাস্তায়", "waterlogging"), ("pani jome ache", "waterlogging"), ("jolabaddho", "waterlogging"),
])
def test_lexicon_new_forms(text, subtype):
    assert classify(text).subtype == subtype, text


def test_jol_matches_alone_but_not_inside_waterlogging():
    assert classify("জল নেই").subtype == "no_water"
    assert classify("জলাবদ্ধতা").subtype == "waterlogging"


def test_vague_counts_less_than_other_supply():
    assert classify("help dhanmondi water").weight < classify("no water").weight
    assert classify("waterlogging").weight == 0


# ---------------------------------------------------------------- scenario B (the demo scenario)
def test_scenario_b_numbers(conn_b):
    o = out(conn_b, DHN)
    d = o["details"]
    assert d["total_reports"] == 10
    assert d["unique_messages"] == 6 and d["echo_ratio"] == 0.4
    assert d["supply_issues"] == 1
    assert d["severity"] == {"no_water": 6, "low_pressure": 2, "vague": 1}
    assert d["unclear_reports"] == 1 and "RPT-B-0006" not in sum(
        [g for g in d["message_groups"] if len(g) > 1], [])
    assert len(d["channels"]) == 3 and d["social_share"] == 0.8
    assert d["burst"]["burst"] is True and d["burst"]["max_in_window"] == 10


def test_scenario_b_is_not_over_certain(conn_b):
    o = out(conn_b, DHN)
    assert o["score"] < 0.6                     # a report flood alone must not look like proof
    assert o["confidence"] < 0.9
    assert any("not proof" in e["text"] for e in o["evidence"])
    assert "report_location" in codes(o)        # 6 of 9 supply reports have no coordinates


def test_viral_flood_lowers_confidence(conn_b):
    o = out(conn_b, DHN)
    assert o["details"]["components"]["viral_flood"] is True
    assert o["confidence"] == 0.67             # 0.77 before the viral-flood cut of 0.1


def test_burst_through_independent_channels_is_not_cut(conn):
    for i, ch in enumerate(["app", "call_center", "app", "ward_booth", "call_center"]):
        add(conn, f"V-{i}", f"2025-12-01T17:{i * 4:02d}:00Z", f"no water message number {i}x", channel=ch, hint=DHN)
    o = out(conn, DHN)
    assert o["details"]["burst"]["burst"] is True
    assert o["details"]["components"]["viral_flood"] is False


def test_scenario_b_wording_similarity_never_merges_different_messages(conn_b):
    links = out(conn_b, DHN)["details"]["links"]
    assert {l["reason"] for l in links} == {"duplicate_of"}


# ---------------------------------------------------------------- dedup rules
def test_duplicate_of_across_dmas_is_not_merged_and_is_flagged(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "no water", hint=UTT)
    add(conn, "T-2", "2025-12-01T17:01:00Z", "no water", hint=MOT, dup="T-1")
    utt, mot = out(conn, UTT), out(conn, MOT)
    assert [tuple(x) for x in mot["details"]["cross_dma_duplicate_of"]] == [("T-2", "T-1")]
    assert "report_review" in codes(mot)
    assert mot["details"]["unique_messages"] == 1 and utt["details"]["unique_messages"] == 1
    assert all("T-2" not in g for g in utt["details"]["message_groups"])


def test_duplicate_of_unknown_target_does_not_crash(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "no water", hint=UTT, dup="DOES-NOT-EXIST")
    o = out(conn, UTT)
    assert [tuple(x) for x in o["details"]["duplicate_of_missing_target"]] == [("T-1", "DOES-NOT-EXIST")]
    assert o["details"]["total_reports"] == 1


def test_identical_text_merges_only_inside_the_time_window(conn):
    add(conn, "T-1", "2025-12-01T16:00:00Z", "no water at all")
    add(conn, "T-2", "2025-12-01T16:10:00Z", "no water at all")      # 10 min later: copy
    add(conn, "T-3", "2025-12-01T17:30:00Z", "no water at all")      # 80 min later: new report
    o = out(conn, GUL, as_of="2025-12-01T18:00:00Z")
    groups = [g for g in o["details"]["message_groups"] if any(i.startswith("T-") for i in g)]
    assert sorted(map(sorted, groups)) == [["T-1", "T-2"], ["T-3"]]


def test_same_wording_in_two_dmas_is_never_merged(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "no water", hint=UTT)
    add(conn, "T-2", "2025-12-01T17:00:00Z", "no water", hint=MOT)
    for dma in (UTT, MOT):
        assert out(conn, dma)["details"]["unique_messages"] == 1
        assert out(conn, dma)["details"]["total_reports"] == 1


# ---------------------------------------------------------------- burst
def _burst_db(conn, n, minutes_apart):
    for i in range(n):
        add(conn, f"B-{i}", f"2025-12-01T17:{i * minutes_apart:02d}:00Z", f"no water message number {i}x", hint=DHN)


def test_four_reports_in_window_is_not_a_burst(conn):
    _burst_db(conn, 4, 5)
    assert out(conn, DHN)["details"]["burst"]["burst"] is False


def test_five_reports_in_window_is_a_burst(conn):
    _burst_db(conn, 5, 5)
    b = out(conn, DHN)["details"]["burst"]
    assert b["burst"] is True and b["max_in_window"] == 5


def test_five_reports_spread_over_two_hours_is_not_a_burst(conn):
    for i in range(5):
        add(conn, f"S-{i}", f"2025-12-01T{16 + i // 3}:{(i % 3) * 20:02d}:00Z", f"no water {i}", hint=DHN)
    assert out(conn, DHN)["details"]["burst"]["burst"] is False


# ---------------------------------------------------------------- issues and location
def test_reports_far_apart_become_two_issues(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "no water road a", lat=23.7563, lon=90.3689, hint=UTT)
    add(conn, "T-2", "2025-12-01T17:05:00Z", "no water road b", lat=23.7663, lon=90.3689, hint=UTT)   # about 1.1 km north
    d = out(conn, UTT)["details"]
    assert d["supply_issues"] == 2


def test_reports_close_together_stay_one_issue(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "no water road a", lat=23.7563, lon=90.3689, hint=UTT)
    add(conn, "T-2", "2025-12-01T17:05:00Z", "low pressure road b", lat=23.7583, lon=90.3689, hint=UTT)   # about 220 m
    assert out(conn, UTT)["details"]["supply_issues"] == 1


def test_no_coordinates_says_location_is_dma_level_only(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "no water", hint=UTT)
    o = out(conn, UTT)
    loc = [e for e in o["evidence"] if e["code"] == "report_location"]
    assert loc and "only known to DMA level" in loc[0]["text"] and "unknown" in loc[0]["text"]
    assert o["details"]["issues"][0]["precision"] == "dma"


def test_unlocated_reports_are_not_assigned_when_two_issues_exist(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "no water road a", lat=23.7563, lon=90.3689, hint=UTT)
    add(conn, "T-2", "2025-12-01T17:05:00Z", "no water road b", lat=23.7663, lon=90.3689, hint=UTT)
    add(conn, "T-3", "2025-12-01T17:06:00Z", "water not coming", hint=UTT)
    d = out(conn, UTT)["details"]
    assert d["supply_issues"] == 2 and d["unlocated_supply_reports"] == ["T-3"]


def test_waterlogging_is_not_supply_evidence(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "waterlogging on the road", hint=UTT)
    o = out(conn, UTT)
    assert o["details"]["supply_reports"] == 0 and o["details"]["unclear_reports"] >= 1 and o["score"] == 0.0


# ---------------------------------------------------------------- window, shape, safety
def test_old_reports_are_outside_the_lookback_window(conn_b):
    # RPT-1020 (Dhanmondi, 2025-11-28) must not count in the current DHN picture
    assert out(conn_b, DHN)["details"]["total_reports"] == 10


def test_dma_without_reports_gets_a_neutral_output(conn):
    o = out(conn, "DMA-UTT-011")
    assert o["score"] == 0.0 and o["freshness"] == "none" and o["confidence"] == 0.5


def test_output_matches_the_team_role_shape(conn_b):
    for o in role3.run(conn_b):
        assert {"dma_id", "role", "version", "as_of", "score", "evidence", "freshness", "confidence",
                "details"} <= set(o)
        assert o["role"] == "reports" and 0.0 <= o["score"] <= 1.0 and 0.0 <= o["confidence"] <= 1.0
        assert all("code" in e and "text" in e for e in o["evidence"])


def test_results_are_sorted_highest_score_first(conn_b):
    scores = [o["score"] for o in role3.run(conn_b)]
    assert scores == sorted(scores, reverse=True)


def test_unassigned_reports_are_listed_not_dropped(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "no water in Mirpur", hint="")
    ids = [r["report_id"] for r in role3.unassigned(conn, as_of=AS_OF)]
    assert "T-1" in ids


def test_no_ground_truth_and_safe_wording():
    for f in pathlib.Path("app/roles/reports").glob("*.py"):
        text = f.read_text(encoding="utf-8").lower()
        assert "ground_truth" not in text and "validation_labels" not in text, f
        for banned in ("theft", "illegal", "culprit"):
            assert banned not in text, (f, banned)


def test_reports_before_a_completed_repair_are_not_counted():
    c = connect(":memory:")
    rebuild(c, scenarios=["E"])           # WO-8831 closed 2025-12-01T20:15Z; GUL reports were sent 16:05-16:14Z
    o = out(c, GUL, as_of="2025-12-02T00:00:00Z")
    c.close()
    assert o["details"]["total_reports"] == 0 and o["details"]["reports_before_repair"] == 3
    assert "before the repair" in o["evidence"][0]["text"] and o["score"] == 0.0


def test_resolved_reports_replace_the_resolved_dma_id_and_review_flag_columns(conn):
    add(conn, "T-1", "2025-12-01T17:00:00Z", "pani nai in Mirpur", hint="")
    add(conn, "T-2", "2025-12-01T17:01:00Z", "Mirpur 10 e pani nai", hint="")
    rows = {r["report_id"]: r for r in role3.resolved_reports(conn)}
    assert rows["T-1"]["resolved_dma_id"] is None and rows["T-1"]["review_flag"] == 1       # bare Mirpur: never guessed
    assert rows["T-2"]["resolved_dma_id"] == "DMA-MDP-007" and rows["T-2"]["review_flag"] == 0
    assert rows["RPT-1001"]["resolved_dma_id"] == GUL and {"map_method", "map_confidence", "language"} <= set(rows["T-1"])


def test_scenario_b_text_shows_the_full_breakdown():
    from app.fusion import policy
    c = connect(":memory:")
    rebuild(c, scenarios=["B"])                 # with the generated history, so Role 1 has a baseline
    res = policy.run(c)
    c.close()
    d = [i for i in res["queue"] if i["dma_id"] == DHN][0]
    text = d["narrative"][0]
    assert "10 reports -> 6 unique messages" in text and "3 kinds of complaint" in text
    assert "6 no water" in text and "1 supply issue" in text and "1 unclear" in text
