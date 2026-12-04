"""Complaint-type keyword lexicon (Bangla / English / Banglish) for Role 3.

STATUS: Bangla phrases reviewed by Member B; the English/Banglish additions and the proximity rules are
waiting for a teammate's check. Change words here only; the classifier has no word lists of its own.

A report is classified from word groups that sit NEAR each other (within MAX_DISTANCE words):
  no_water      water word near a 'none' word / negative phrase ("পানি নেই", "no water", "water cut", "pani ashe na"),
                or 'dry' near a supply word ("WASA line dry", "tap dry")
  low_pressure  pressure/water word near a 'low' word ("চাপ কম", "low pressure", "pani kom"), or "trickle"
  vague         water word near a help/problem word ("help dhanmondi water")
  waterlogging  drainage words or phrases ("জলাবদ্ধতা", "waterlogging", "পানি জমে") - a different problem (not supply)
Rules agreed with Member B: no_water, low_pressure and vague are SUPPLY problems (vague counts with lower
weight); waterlogging, mixed reports (e.g. "waterlogging or no water") and reports with no keyword are
'unclear' and are NOT counted as supply evidence. Dirty / smelly water reports are out of scope for now and
stay 'unclear' (known limitation, listed in the data note).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .normalize import fold, has_bangla, tokens

LEXICON_STATUS = "Bangla reviewed by Member B; English/Banglish additions and proximity rules pending teammate check"

MAX_DISTANCE = 5   # a state word must be within this many words of its subject word

WATER = ["water", "pani", "jol", "supply", "পানি", "জল", "জলের"]
PRESSURE = ["pressure", "chap", "cap", "চাপ"]
NONE_STATES = ["no", "nai", "nei", "nay", "নেই", "নাই", "বন্ধ", "bondho", "bondh", "stopped", "off", "cut",
               "gone", "without"]
NEG_PHRASES = ["ashe na", "ase na", "aschhe na", "asche na", "pacchi na", "pachi na", "pai na",
               "ashena", "asena", "aschena", "paina", "not coming", "not getting", "not come",
               "আসে না", "আসছে না", "পাচ্ছি না", "পাই না", "আসেনা", "পাইনা"]
STANDALONE_NO_WATER = ["dry"]
SUPPLY_CONTEXT = ["wasa", "line", "tap", "pipe", "supply", "connection", "ওয়াসা", "কল", "লাইন"]
LOW_STATES = ["low", "kom", "kam", "কম", "weak", "less", "slow", "slowly", "আস্তে", "aste", "ধীরে", "dhire"]
STANDALONE_LOW = ["trickle"]
VAGUE_WORDS = ["help", "problem", "issue", "please", "pls", "urgent", "সমস্যা", "somossha", "shomossha", "সাহায্য", "ঝামেলা", "jhamela", "jhamila"]
WATERLOGGING = ["waterlogging", "waterlogged", "flood", "flooded", "জলাবদ্ধতা", "জলাবদ্ধ", "jolabaddho",
                "jolaboddho", "ড্রেন", "drain", "উপচে", "overflow", "overflowing"]
WATERLOG_PHRASES = ["পানি জমে", "পানি জমেছে", "pani jome", "pani jomeche"]

# How much one distinct message counts as supply evidence (only 'vague' is lower, as agreed).
WEIGHTS = {"no_water": 1.0, "low_pressure": 1.0, "vague": 0.4}

_GROUPS = ("WATER", "PRESSURE", "NONE_STATES", "NEG_PHRASES", "STANDALONE_NO_WATER", "SUPPLY_CONTEXT",
           "LOW_STATES", "STANDALONE_LOW", "VAGUE_WORDS", "WATERLOGGING", "WATERLOG_PHRASES")
_F = {name: [fold(w).split(" ") for w in globals()[name]] for name in _GROUPS}

Hit = tuple[int, int, str]   # (first token index, last token index, text)


def _tok_match(token: str, word: str) -> bool:
    """Exact match; Bangla words of 4+ letters also match with an ending (পানির = পানি + র)."""
    if token == word:
        return True
    return has_bangla(word) and len(word) >= 4 and token.startswith(word)


def _hits(toks: list[str], *groups: str) -> list[Hit]:
    out: list[Hit] = []
    for g in groups:
        for words in _F[g]:
            n = len(words)
            for i in range(len(toks) - n + 1):
                if all(_tok_match(toks[i + j], words[j]) for j in range(n)):
                    out.append((i, i + n - 1, " ".join(words)))
    return out


def _near(a: list[Hit], b: list[Hit]) -> list[tuple[Hit, Hit]]:
    """Pairs (x, y) whose token spans are at most MAX_DISTANCE words apart."""
    return [(x, y) for x in a for y in b
            if x is not y and max(y[0] - x[1], x[0] - y[1]) <= MAX_DISTANCE]


@dataclass
class Classification:
    kind: str                  # 'supply' | 'unclear'
    subtype: str               # no_water | low_pressure | vague | waterlogging | mixed | no_keyword
    weight: float              # supply evidence weight (0 for unclear)
    matched: list[str] = field(default_factory=list)


def _words(pairs: list[tuple[Hit, Hit]]) -> list[str]:
    seen: list[str] = []
    for x, y in pairs:
        for t in (x[2], y[2]):
            if t not in seen:
                seen.append(t)
    return seen


def classify(text: str) -> Classification:
    toks = tokens(text)
    water, pressure = _hits(toks, "WATER"), _hits(toks, "PRESSURE")
    waterlog = _hits(toks, "WATERLOGGING", "WATERLOG_PHRASES")

    no_water = _near(water, _hits(toks, "NONE_STATES", "NEG_PHRASES")) \
        + _near(_hits(toks, "STANDALONE_NO_WATER"), _hits(toks, "SUPPLY_CONTEXT"))
    low = _near(pressure + water, _hits(toks, "LOW_STATES"))
    standalone_low = _hits(toks, "STANDALONE_LOW")
    vague = _near(water, _hits(toks, "VAGUE_WORDS"))

    if waterlog:
        sub = "mixed" if (no_water or low or standalone_low or vague) else "waterlogging"
        return Classification("unclear", sub, 0.0, [h[2] for h in waterlog])
    if no_water:
        return Classification("supply", "no_water", WEIGHTS["no_water"], _words(no_water))
    if low or standalone_low:
        return Classification("supply", "low_pressure", WEIGHTS["low_pressure"],
                              _words(low) + [h[2] for h in standalone_low])
    if vague:
        return Classification("supply", "vague", WEIGHTS["vague"], _words(vague))
    return Classification("unclear", "no_keyword", 0.0, [])
