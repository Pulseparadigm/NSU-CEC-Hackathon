"""Task 1 tests: normalisation, language detection, report -> DMA mapping."""
import pytest

from app.roles.reports.language import detect_language
from app.roles.reports.mapping import map_report
from app.roles.reports.normalize import clean_text, tokens
from app.roles.reports.pipeline import (DEFAULT_INPUTS, clean_reports, default_gazetteer,
                                        read_reports)

GUL, DHN, MDP7, MDP19 = "DMA-GUL-014", "DMA-DHN-003", "DMA-MDP-007", "DMA-MDP-019"


@pytest.fixture(scope="module")
def gaz():
    return default_gazetteer()


def row(text="", hint="", landmark="", lat="", lon=""):
    return {"text": text, "dma_id_hint": hint, "landmark": landmark, "lat": lat, "lon": lon}


# ---------------------------------------------------------------- normalisation
def test_bangla_digits_become_ascii():
    assert clean_text("ধানমন্ডি ২৭-এ পানি নেই") == "ধানমন্ডি 27 এ পানি নেই"


def test_punctuation_case_and_spaces():
    assert clean_text("  Low   PRESSURE!!  near, Beribadh... ") == "low pressure near beribadh"


def test_spelling_variants_fold_to_same_tokens():
    assert "".join(tokens("বেড়িবাঁধ")) == "".join(tokens("বেড়িবাধ"))      # candrabindu optional
    assert "".join(tokens("Beri Bandh")) == "".join(tokens("Beribandh"))    # spacing variants


# ---------------------------------------------------------------- language
@pytest.mark.parametrize("text,expected", [
    ("মোহাম্মদপুর বেড়িবাধে পানির চাপ খুব কম", "bn"),
    ("Low pressure near Beribadh WASA line", "en"),
    ("Mirpur 10 e shower e pani kom", "banglish"),     # labelled 'en' in the CSV
    ("Dhanmondi road e matro trickle", "banglish"),
    ("help dhanmondi water", "en"),
    ("Dhanmondi 27 এ পানি নেই", "mixed"),
    ("", "unknown"),
])
def test_language_detection(text, expected):
    assert detect_language(text) == expected


# ---------------------------------------------------------------- mapping: sample data
def test_every_sample_report_maps_without_review():
    rows = []
    for p in DEFAULT_INPUTS:
        rows += read_reports(p)
    out = {r.report_id: r for r in clean_reports(rows)}
    assert len(out) == 15
    assert all(not r.needs_review for r in out.values())
    assert {out[i].dma_id for i in out if i.startswith("RPT-B")} == {DHN}
    assert out["RPT-1001"].dma_id == GUL and out["RPT-1010"].dma_id == MDP7


def test_burst_reports_without_hint_use_text_alias(gaz):
    for text in ("WASA line dry Dhanmondi 27", "low pressure dhanmondi", "help dhanmondi water"):
        m = map_report(row(text, landmark="Dhanmondi 27"), gaz)
        assert (m.dma_id, m.method) == (DHN, "text_alias"), text


def test_label_errors_are_flagged():
    rows = read_reports(DEFAULT_INPUTS[0])
    out = {r.report_id: r for r in clean_reports(rows)}
    assert out["RPT-1010"].lang_label_wrong          # labelled en, is Banglish
    assert out["RPT-1003"].lang_label_wrong          # labelled mixed, is Bangla
    assert not out["RPT-1001"].lang_label_wrong


# ---------------------------------------------------------------- mapping: rules
def test_bangla_digits_and_script_match_alias(gaz):
    assert map_report(row("ধানমন্ডি ২৭ এ পানি নেই"), gaz).dma_id == DHN


def test_bangla_suffix_on_place_name(gaz):
    m = map_report(row("বেড়িবাধে পানি আসে না"), gaz)    # 'at Beribadh'
    assert (m.dma_id, m.method) == (GUL, "text_alias")


def test_fuzzy_typo_is_lower_confidence(gaz):
    m = map_report(row("no water at Mirpurr 10"), gaz)
    assert m.dma_id == MDP7 and m.method == "text_alias_fuzzy" and m.confidence < 0.9


@pytest.mark.parametrize("text", ["Mirpur e pani nai", "মিরপুর এ পানি নেই", "water problem in Mirpur"])
def test_bare_mirpur_is_ambiguous_and_goes_to_review(text, gaz):
    m = map_report(row(text), gaz)
    assert m.dma_id is None and m.needs_review and m.review_reason.startswith("ambiguous_text")


def test_mirpur_with_number_is_not_ambiguous(gaz):
    assert map_report(row("Mirpur 12 pani nai"), gaz).dma_id == MDP19


def test_two_places_in_one_report_is_ambiguous(gaz):
    m = map_report(row("no water in Dhanmondi and Uttara"), gaz)
    assert m.dma_id is None and m.needs_review


def test_hint_wins_but_conflict_is_flagged(gaz):
    m = map_report(row("Low pressure at Jatrabari", hint=GUL), gaz)
    assert m.dma_id == GUL and m.conflict and m.needs_review
    assert "hint_conflicts_with_text" in m.review_reason


def test_unknown_hint_is_ignored_not_trusted(gaz):
    m = map_report(row("low pressure Beribadh", hint="DMA-XXX-999"), gaz)
    assert m.dma_id == GUL and any(n.startswith("unknown_hint") for n in m.notes)


def test_landmark_column_used_when_text_has_no_place(gaz):
    m = map_report(row("চাপ একদম কম", landmark="Dhanmondi 27"), gaz)
    assert (m.dma_id, m.method) == (DHN, "landmark_column")


def test_no_place_at_all_goes_to_review(gaz):
    m = map_report(row("চাপ একদম কম"), gaz)
    assert m.dma_id is None and m.needs_review and m.review_reason == "no_location"


def test_landmark_without_alias_match_goes_to_review(gaz):
    m = map_report(row("no water", landmark="Unknown Bazar"), gaz)
    assert m.dma_id is None and m.needs_review


# ---------------------------------------------------------------- coordinates
def test_coordinates_inside_polygon(gaz):
    m = map_report(row("no water", lat="23.7568", lon="90.3685"), gaz)    # inside GUL polygon
    assert (m.dma_id, m.method) == (GUL, "polygon")


def test_coordinates_nearest_centroid_is_low_confidence_review(gaz):
    m = map_report(row("no water", lat="23.7462", lon="90.3825"), gaz)    # next to DHN centroid
    assert m.dma_id == DHN and m.method == "nearest_centroid" and m.needs_review


def test_coordinates_far_from_everything_stay_unmapped(gaz):
    m = map_report(row("no water", lat="22.0", lon="91.0"), gaz)
    assert m.dma_id is None and m.needs_review


def test_missing_latlon_is_normal(gaz):
    m = map_report(row("low pressure Beribadh", lat="", lon=""), gaz)
    assert m.dma_id == GUL and not m.needs_review


def test_missing_keys_and_bad_values_do_not_crash(gaz):
    # JSON-style rows may lack keys entirely, or carry None / junk values
    assert map_report({"text": "low pressure Beribadh"}, gaz).dma_id == GUL
    assert map_report({"text": "no water", "lat": None, "lon": None}, gaz).dma_id is None
    assert map_report({"text": "no water", "lat": "abc", "lon": "nan"}, gaz).needs_review
    assert map_report({"text": None, "dma_id_hint": None}, gaz).needs_review


def test_ground_truth_is_not_used_anywhere():
    import pathlib
    for f in pathlib.Path("app/roles/reports").glob("*.py"):
        assert "ground_truth" not in f.read_text(encoding="utf-8"), f
