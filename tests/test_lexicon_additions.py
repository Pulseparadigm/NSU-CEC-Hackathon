"""The 12 keyword additions confirmed by the user (slowly / trouble / drain overflow) and the wider window."""
import pytest

from app.roles.reports.lexicon import MAX_DISTANCE, classify


def sub(text):
    return classify(text).subtype


@pytest.mark.parametrize("text", ["pani aste ashe", "পানি আস্তে আসছে", "pani dhire ashe", "পানি ধীরে আসছে", "water comes slowly"])
def test_slowly_words_are_low_pressure(text):
    assert sub(text) == "low_pressure"


@pytest.mark.parametrize("text", ["pani niye jhamela", "pani niye jhamila", "পানি নিয়ে ঝামেলা"])
def test_trouble_words_are_vague_supply_complaints(text):
    assert sub(text) == "vague"


@pytest.mark.parametrize("text", ["ড্রেন উপচে পানি", "drain overflowing near market", "drain overflow in Mirpur", "ড্রেন জমে পানি"])
def test_drain_overflow_is_waterlogging_not_supply(text):
    assert sub(text) == "waterlogging"


@pytest.mark.parametrize("text", ["dry season is here", "slow internet today", "the slowly growing tree"])
def test_false_alarm_traps_stay_unclear(text):
    assert sub(text) == "no_keyword"


def test_a_long_place_name_between_help_and_water_still_counts():
    assert MAX_DISTANCE == 5
    assert sub("help Dhanmondi Road 27 water") == "vague"
