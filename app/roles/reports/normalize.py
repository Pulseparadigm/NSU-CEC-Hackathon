"""Text normalisation for Bangla / Banglish / English citizen reports.

Two levels:
  clean_text(text)  readable cleaned text (NFC, lowercase, ASCII digits, no punctuation)
  tokens(text)      tokens folded for matching (also drops diacritics that people spell inconsistently)
"""
from __future__ import annotations

import re
import unicodedata

# Bangla digits -> ASCII digits
_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

# Characters people spell inconsistently or that are invisible:
#   U+0981 candrabindu, U+09BC nukta, zero-width chars, BOM
_FOLD_DROP = {"ঁ", "়", "​", "‌", "‍", "﻿"}
_ZERO_WIDTH = {"​", "‌", "‍", "﻿"}

_ELONGATION = re.compile(r"(.)\1{2,}")  # "pleaseee" -> "pleasee"


def clean_text(text: str) -> str:
    """NFC, lowercase, Bangla digits -> ASCII, punctuation -> space, collapse spaces."""
    if not text:
        return ""
    s = unicodedata.normalize("NFC", text).lower().translate(_BN_DIGITS)
    out = []
    for ch in s:
        if ch in _ZERO_WIDTH:
            continue
        cat = unicodedata.category(ch)[0]
        out.append(ch if cat in ("L", "N", "M") else " ")  # letters, numbers, combining marks
    s = _ELONGATION.sub(r"\1\1", "".join(out))
    return re.sub(r"\s+", " ", s).strip()


def fold(text: str) -> str:
    """Matching form: clean_text without inconsistent diacritics."""
    return "".join(ch for ch in clean_text(text) if ch not in _FOLD_DROP)


def tokens(text: str) -> list[str]:
    """Folded tokens (whitespace separated)."""
    f = fold(text)
    return f.split(" ") if f else []


def has_bangla(text: str) -> bool:
    return any("ঀ" <= ch <= "৿" for ch in text or "")
