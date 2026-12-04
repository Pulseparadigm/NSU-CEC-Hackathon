"""Complaint-type keyword lexicon (Bangla / English / Banglish) for Role 3.

STATUS: DRAFT - drafted by Claude, MUST be checked by a Bangla reader before it is treated as final.
Change words here only; the classifier below has no word lists of its own.

A report is classified from word groups that occur ANYWHERE in the same (short) report:
  no_water      water word + a 'none' word or negative verb  ("পানি নেই", "no water", "pani ashe na"),
                or a standalone word such as "dry"
  low_pressure  pressure word + a 'low' word, or water word + a 'low' word ("চাপ কম", "low pressure", "pani kom"),
                or "trickle"
  vague         water word + a help/problem word ("help dhanmondi water")
  waterlogging  drainage words ("জলাবদ্ধতা", "waterlogging") - a different problem (not supply)
Rules agreed with Member B: no_water, low_pressure and vague are SUPPLY problems (vague counts with lower
weight); waterlogging, mixed reports (e.g. "waterlogging or no water") and reports with no keyword are
'unclear' and are NOT counted as supply evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .normalize import fold, has_bangla, tokens

LEXICON_STATUS = "draft: pending review by a Bangla reader"

WATER = ["water", "pani", "jol", "পানি", "জল"]
PRESSURE = ["pressure", "chap", "cap", "চাপ"]
NONE_STATES = ["no", "nai", "nei", "nay", "নেই", "নাই", "বন্ধ", "bondho", "bondh", "stopped", "off", "cut",
               "gone", "without"]
NEG_PHRASES = ["ashe na", "ase na", "aschhe na", "asche na", "pacchi na", "pachi na", "pai na",
               "not coming", "not getting", "not come", "আসে না", "আসছে না", "পাচ্ছি না", "পাই না"]
STANDALONE_NO_WATER = ["dry"]
LOW_STATES = ["low", "kom", "kam", "কম", "weak", "less", "slow"]
STANDALONE_LOW = ["trickle"]
VAGUE_WORDS = ["help", "problem", "issue", "please", "pls", "urgent", "সমস্যা", "somossha", "shomossha", "সাহায্য"]
WATERLOGGING = ["waterlogging", "waterlogged", "flood", "flooded", "জলাবদ্ধতা", "জলাবদ্ধ", "জমে"]

# How much one distinct message counts as supply evidence (only 'vague' is lower, as agreed).
WEIGHTS = {"no_water": 1.0, "low_pressure": 1.0, "vague": 0.4}


def _fold_all(words: list[str]) -> list[list[str]]:
    return [fold(w).split(" ") for w in words]


_F = {name: _fold_all(globals()[name]) for name in (
    "WATER", "PRESSURE", "NONE_STATES", "NEG_PHRASES", "STANDALONE_NO_WATER", "LOW_STATES",
    "STANDALONE_LOW", "VAGUE_WORDS", "WATERLOGGING")}


def _tok_match(token: str, word: str) -> bool:
    """Exact match; Bangla words of 4+ letters also match with a suffix (পানির = পানি + র)."""
    if token == word:
        return True
    return has_bangla(word) and len(word) >= 4 and token.startswith(word)


def _find(toks: list[str], group: str) -> list[str]:
    """Words/phrases of the lexicon group found in the tokens (consecutive match for phrases)."""
    found = []
    for words in _F[group]:
        n = len(words)
        for i in range(len(toks) - n + 1):
            if all(_tok_match(toks[i + j], words[j]) for j in range(n)):
                found.append(" ".join(words))
                break
    return found


@dataclass
class Classification:
    kind: str                  # 'supply' | 'unclear'
    subtype: str               # no_water | low_pressure | vague | waterlogging | mixed | no_keyword
    weight: float              # supply evidence weight (0 for unclear)
    matched: list[str] = field(default_factory=list)


def classify(text: str) -> Classification:
    toks = tokens(text)
    water, pressure = _find(toks, "WATER"), _find(toks, "PRESSURE")
    none_state = _find(toks, "NONE_STATES") + _find(toks, "NEG_PHRASES")
    low_state = _find(toks, "LOW_STATES")
    waterlog = _find(toks, "WATERLOGGING")

    no_water = (water and none_state) or _find(toks, "STANDALONE_NO_WATER")
    low = (pressure and low_state) or (water and low_state) or _find(toks, "STANDALONE_LOW")
    vague = water and _find(toks, "VAGUE_WORDS")

    if waterlog:
        sub = "mixed" if (no_water or low or vague) else "waterlogging"
        return Classification("unclear", sub, 0.0, waterlog + water + none_state)
    if no_water:
        return Classification("supply", "no_water", WEIGHTS["no_water"], water + none_state + _find(toks, "STANDALONE_NO_WATER"))
    if low:
        return Classification("supply", "low_pressure", WEIGHTS["low_pressure"], pressure + water + low_state + _find(toks, "STANDALONE_LOW"))
    if vague:
        return Classification("supply", "vague", WEIGHTS["vague"], water + _find(toks, "VAGUE_WORDS"))
    return Classification("unclear", "no_keyword", 0.0, [])
