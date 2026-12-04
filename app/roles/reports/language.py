"""Rule-based language detection for Bangla / Banglish / English reports.

No ML model: Bangla script is detected from its Unicode block; Banglish (Bangla written in
Latin letters) is detected with a small word list. The list is deliberately short and should
be extended as new reports are seen. The label in the CSV is NOT trusted.
"""
from __future__ import annotations

from .normalize import clean_text

# Common Banglish words seen in water complaints. Very short/ambiguous words ("e", "na") are
# left out on purpose because they also occur in English.
BANGLISH_WORDS = frozenset({
    "pani", "jol", "kom", "kam", "nai", "nei", "ase", "ashe", "ache", "chap", "cap", "bondho",
    "bondh", "hocche", "hoy", "hobe", "matro", "khub", "onek", "puro", "pura", "raat", "rat",
    "shokal", "sokal", "bikel", "ekdom", "ekhon", "kokhon", "dorkar", "shower", "lagbe",
    "pacchi", "pachi", "dhukche", "ashchhe", "aschhe", "tole", "line",
})
# "line" and "shower" are English too; they only count when another Banglish word is present
_WEAK = frozenset({"line", "shower", "tole"})


def detect_language(text: str) -> str:
    """Return 'bn', 'mixed', 'banglish', 'en' or 'unknown'."""
    bn = lat = 0
    for ch in text or "":
        if "ঀ" <= ch <= "৿" and ch.isalpha():
            bn += 1
        elif ("a" <= ch.lower() <= "z"):
            lat += 1
    if bn + lat == 0:
        return "unknown"
    if bn:
        return "bn" if bn / (bn + lat) >= 0.7 else "mixed"
    words = set(clean_text(text).split())
    strong = (words & BANGLISH_WORDS) - _WEAK
    return "banglish" if strong else "en"


def label_agrees(label: str, detected: str) -> bool:
    """Compare the CSV label with our detection (treat banglish/mixed loosely)."""
    label = (label or "").strip().lower()
    if label == detected:
        return True
    return label == "mixed" and detected in ("mixed", "banglish")
