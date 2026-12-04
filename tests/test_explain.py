"""Explanation and Bangla alert tests: stored numbers only, safe wording, Bangla digits, no blank panels."""
import json
import re
from functools import lru_cache

import pytest

from app.fusion import build_queue, explain, policy
from app.ingest import connect, rebuild

GUL, DHN, MDP7, JTR, MDP19 = "DMA-GUL-014", "DMA-DHN-003", "DMA-MDP-007", "DMA-JTR-002", "DMA-MDP-019"
BN_RANGE = re.compile("[ঀ-৿]")
BANNED_EN = ("theft", "illegal", "confirmed", "culprit")
BANNED_BN = ("চুরি", "অবৈধ", "দোষী", "নিশ্চিত")        # theft, illegal, guilty, certain/confirmed


@lru_cache(maxsize=None)
def queue(scenarios=()):
    c = connect(":memory:")
    rebuild(c, scenarios=list(scenarios))
    q = build_queue(c)
    c.close()
    return {i["dma_id"]: i for i in q}


def numbers(text: str) -> set[str]:
    text = re.sub(r"(DMA|WO|SITE|CREW)-[A-Z0-9-]+", "", text)                 # ids
    text = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", "", text)          # timestamps
    return set(re.findall(r"\d+(?:\.\d+)?", text))


# ---------------------------------------------------------------- Bangla digits
def test_bangla_digits_conversion():
    assert explain.bn_digits(10) == "১০" and explain.bn_digits("20:32") == "২০:৩২" and explain.bn_digits(17.5) == "১৭.৫"


# ---------------------------------------------------------------- the alert
def test_alert_uses_bangla_digits_and_keeps_dma_ids():
    a = queue()[GUL]["alert_bn"]
    assert BN_RANGE.search(a) and "DMA-GUL-014" in a
    assert not re.search("[0-9]", a.replace("DMA-GUL-014", "")), "ASCII digits outside the DMA id"
    assert "১৭%" in a and "৩টি অভিযোগ" in a                      # numbers from stored data, in Bangla digits


def test_alert_has_the_sample_structure():
    a = queue()[GUL]["alert_bn"]
    for part in ("আস্থা", "পরবর্তী নিরাপদ পদক্ষেপ", "যাচাই প্রয়োজন", "স্বয়ংক্রিয়ভাবে কিছু পাঠানো হয়নি"):
        assert part in a, part
    assert "শব্দ শনাক্তকারী যন্ত্র" in a                           # acoustic survey step, as in the problem statement


def test_alert_confidence_word_matches_the_band():
    assert "আস্থা উচ্চ" in queue()[GUL]["alert_bn"]                  # 0.87
    assert "আস্থা মাঝারি" in queue(("B",))[DHN]["alert_bn"]         # 0.64
    assert "আস্থা কম" in queue(("C",))[MDP7]["alert_bn"]            # 0.35


def test_alert_for_a_stale_feed_shows_the_local_last_live_time():
    a = queue(("C",))[GUL]["alert_bn"]
    assert "২০:৩২" in a and "স্থানীয় সময়" in a and "হালনাগাদ হয়নি" in a      # 14:32Z is 20:32 in Dhaka (UTC+6)
    assert "১০:০৫" not in a
    assert "১৬:০৫" in queue(("C",))[MDP7]["alert_bn"]                          # 10:05Z


def test_alert_for_scenario_b_says_verify_first_with_the_burst_numbers():
    a = queue(("B",))[DHN]["alert_bn"]
    assert "১০টি অভিযোগ" in a and "৬টি ভিন্ন বার্তা" in a and "১৮ মিনিটে" in a
    assert "যাচাই জরুরি" in a and "অভিযোগগুলো মাঠ পর্যায়ে যাচাই করা" in a


def test_alert_for_billing_artifact_says_not_a_leak_and_meter_check():
    a = queue(("A",))[JTR]["alert_bn"]
    assert "লিক নয়" in a and "মিটার যাচাই করা" in a


def test_alert_for_leak_with_demand_surge_names_both_causes():
    a = queue(("D",))[MDP7]["alert_bn"]
    assert "গরমের কারণে পানির চাহিদা" in a and "লিকের সন্দেহ" in a


def test_quiet_and_closed_dmas_have_no_alert():
    assert queue()[MDP19]["alert_bn"] is None
    assert queue(("E",))[GUL]["alert_bn"] is None


def test_alert_has_no_known_spelling_mistake_and_a_sane_length():
    for sc in ((), ("A",), ("B",), ("C",), ("D",)):
        for i in queue(sc).values():
            if i["alert_bn"]:
                assert "সম্পাব্য" not in i["alert_bn"] and 80 < len(i["alert_bn"]) < 700


# ---------------------------------------------------------------- the English explanation
@lru_cache(maxsize=None)
def raw(scenarios=()):
    c = connect(":memory:")
    rebuild(c, scenarios=list(scenarios))
    res = policy.run(c)
    c.close()
    return res["queue"] + res["closed"]


def floats(text: str) -> set[float]:
    return {float(x) for x in numbers(text)}


@pytest.mark.parametrize("sc", [(), ("A",), ("B",), ("C",), ("D",), ("E",)])
def test_english_explanation_never_invents_a_number(sc):
    """Every number in the text must trace back to a stored value (facts, evidence, narrative) - compared as numbers."""
    for i in raw(sc):
        text = explain.explanation_en(i)
        allowed = (floats(json.dumps(i["facts"], default=str)) | floats(json.dumps(i["evidence"], default=str))
                   | floats(" ".join(i["narrative"])) | floats(json.dumps(i["alternatives"], default=str))
                   | {round(i["confidence"], 2), round(i["priority"], 2), 400.0, 24.0})
        extra = floats(text) - allowed
        assert not extra, (i["dma_id"], extra, text)


def test_bangla_alert_numbers_trace_back_to_stored_values():
    for i in raw(("B",)):
        alert = explain.alert_bn(i)
        if not alert:
            continue
        back = alert.translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789"))
        allowed = floats(json.dumps(i["facts"], default=str)) | {24.0, 20.0}
        got = {float(x) for x in re.findall("[0-9]+(?:[.][0-9]+)?", re.sub("DMA-[A-Z0-9-]+", "", back))}
        local_hhmm = {float(x) for x in re.findall("[0-9]+", " ".join(re.findall("[0-9]{2}:[0-9]{2}", back)))}
        assert not (got - allowed - local_hhmm), (i["dma_id"], got - allowed)


def test_english_explanation_covers_the_key_points():
    t = queue()[GUL]["explanation_en"]
    for part in ("21.5 kL/h", "18.3 kL/h", "+17%", "WO-8831", "clinic", "needs verification", "A person decides"):
        assert part in t, part


def test_stale_explanation_states_the_real_cap_and_value():
    t = queue(("C",))[GUL]["explanation_en"]
    assert "capped at 0.6 (now 0.56)" in t and "2025-12-01T14:32:00Z" in t
    assert "capped at 0.35 (now 0.35)" in queue(("C",))[MDP7]["explanation_en"]


def test_no_blank_panels_anywhere():
    for sc in ((), ("B",), ("C",)):
        for i in queue(sc).values():
            assert i["explanation_en"] and i["next_step"] and i["factors"] and i["evidence"] and i["human_decisions"]


# ---------------------------------------------------------------- safe wording
@pytest.mark.parametrize("sc", [(), ("A",), ("B",), ("C",), ("D",), ("E",)])
def test_safe_wording_in_both_languages(sc):
    for i in queue(sc).values():
        text = (i["explanation_en"] + " " + (i["alert_bn"] or "")).lower()
        for w in BANNED_EN + BANNED_BN:
            assert w not in text, (i["dma_id"], w)


def test_the_draft_status_of_the_bangla_wording_is_recorded():
    assert "reviewed by Member A" in explain.BN_STATUS
