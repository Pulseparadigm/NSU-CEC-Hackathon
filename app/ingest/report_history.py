"""Citizen-report history: a 28-day background of synthetic reports per DMA, and the
"normal report rate" Member B's Role 3 compares a burst against (replaces its fixed
placeholder of 1 report per 6 h for every DMA).

Where it is stored: table `report_history` (same columns as `reports`, plus `dma_id` = the DMA
the report was generated for and `category` = the complaint type it was written as; both are for
counting and evaluating Member B's text cleaning only, never inputs to ranking; source='generated').
It is kept OUT of the live `reports` table on purpose, so old background reports never
show up in the queue, in Role 3's 24 h window, or in Member C's built-in ranker.

Model (seeded per DMA, `report_history_v1`):
- window 2025-11-04 00:00Z to 2025-11-28 00:00Z (ends before any Data_Pack report and well
  outside the 24 h "current" window at the baseline clock)
- reports per day ~ Poisson(lambda), lambda = 3.0 x population / 40 000 (about 1 per 8 h for an
  average DMA), times spread over the day with an evening peak (16:00-20:00Z = 22:00-02:00 local is
  low; 02:00-06:00Z and 11:00-15:00Z = morning and evening local peaks are high)
- mix: 45 % low pressure, 25 % no water, 15 % vague, 10 % waterlogging, 5 % other;
  languages ~ 45 % Bangla, 30 % Banglish (label "mixed": the schema allows it and Member B's
  language check treats it as Banglish; the Data_Pack labels some Banglish "en", which B flags), 25 % English;
  channels app / call_center / social / ward_booth; 60 % carry coordinates near the DMA centroid
Injected clusters (labels in validation_labels, source='generated_reports'):
- DMA-MOT-012 2025-11-10..11: 9 extra supply complaints spread over 2 days while its generated
  metrics show a leak -> `report_cluster_corroborated`
- DMA-UTT-011 2025-11-20 10:00Z: 7 social posts in 25 min (mostly copies), metrics flat
  -> `report_cluster_unverified` (a viral false alarm)
The normal rate uses the MEDIAN daily count, so cluster days do not inflate it.
"""
from __future__ import annotations

import sqlite3
import zlib
from datetime import date, datetime, timedelta, timezone
from statistics import median

import numpy as np

from .validate import format_ts, validate_row

VERSION = "report_history_v1"
START, END = date(2025, 11, 4), date(2025, 11, 28)  # END exclusive
BASE_PER_DAY = 3.0
POP_REF = 40_000
HOUR_WEIGHTS = np.array([1, 1, 3, 4, 4, 3, 2, 2, 2, 2, 2, 3, 3, 4, 4, 3, 1, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 1], float)

TEMPLATES = {  # category -> language -> texts ({bn}/{en} = landmark alias, {bn_at} = Bangla alias + "in/at" ending)
    "low_pressure": {
        "bn": ["{bn_at} পানির চাপ কম", "{bn} এলাকায় চাপ একদম কম", "পানি খুব আস্তে আসে, {bn}"],
        "en": ["{en} e pani kom ashe", "{en} pressure khub kom", "pani aste ashe {en}"],
        "eng": ["Low pressure near {en}", "Very weak water flow at {en}", "Water pressure is low in {en}"],
    },
    "no_water": {
        "bn": ["{bn_at} পানি নেই", "সকাল থেকে পানি নেই {bn}", "{bn_at} লাইনে পানি আসে না"],
        "en": ["{en} e pani nai", "sokal theke pani nai {en}", "{en} line e pani ashe na"],
        "eng": ["No water at {en} since morning", "Water supply off in {en}", "No water in the line, {en}"],
    },
    "vague": {
        "bn": ["{bn_at} পানির সমস্যা", "পানির সমস্যা হচ্ছে"],
        "en": ["{en} pani problem", "pani niye jhamela {en}"],
        "eng": ["Water problem in {en}", "help {en} water"],
    },
    "waterlogging": {
        "bn": ["{bn} রাস্তায় জলাবদ্ধতা", "{bn_at} ড্রেন উপচে পড়ছে"],
        "en": ["{en} rastay pani jome ase", "{en} e drain theke pani uthche"],
        "eng": ["Road flooded near {en}", "Drain overflowing at {en}"],
    },
    "other": {
        "bn": ["{bn_at} বিদ্যুৎ নেই", "{bn_at} পানি ময়লা"],
        "en": ["{en} current nai", "{en} pani moila"],
        "eng": ["No electricity in {en}", "Dirty water at {en}"],
    },
}
CATEGORY_P = {"low_pressure": 0.45, "no_water": 0.25, "vague": 0.15, "waterlogging": 0.10, "other": 0.05}
LANG_P = {"bn": 0.45, "en": 0.30, "eng": 0.25}  # template keys: "en" = Banglish, "eng" = English
LANG_LABEL = {"bn": "bn", "en": "mixed", "eng": "en"}  # Banglish -> "mixed"
CHANNEL_P = {"app": 0.3, "call_center": 0.25, "social": 0.35, "ward_booth": 0.1}

REPORT_COLUMNS = ("report_id", "ts", "channel", "text", "language", "landmark", "dma_id_hint", "lat", "lon", "duplicate_of")


BN_DIGITS = set("০১২৩৪৫৬৭৮৯0123456789")
BN_VOWEL_SIGNS = set("িীুূৃেৈোৌ")  # ending in one of these -> "তে" (ধানমন্ডিতে, পল্লবীতে)


def bn_locative(place: str) -> str:
    """Bangla place name + the 'in/at' ending, as people write it:
    number -> "-এ" (ধানমন্ডি ২৭-এ), "া" -> "য়" (ঢাকায়), other vowel sign -> "তে" (পল্লবীতে),
    consonant -> "ে" joined to it (মতিঝিলে, জনসন রোডে)."""
    place = place.strip()
    last = place[-1:]
    if not last or last in BN_DIGITS or not ("\u0980" <= last <= "\u09FF"):
        return f"{place}-এ"
    if last == "া":
        return place + "য়"
    if last in BN_VOWEL_SIGNS or last in "অআইঈউঊএঐওঔ":
        return place + "তে"
    if last in "্ংঃঁ":
        return f"{place}-এ"
    return place + "ে"


def _aliases(conn: sqlite3.Connection) -> dict[str, dict]:
    out = {}
    for r in conn.execute("SELECT dma_id, landmark, aliases, lat, lon FROM landmarks"):
        al = [a.strip() for a in (r["aliases"] or "").split("|") if a.strip()]
        bn = [a for a in al if any("ঀ" <= ch <= "৿" for ch in a)] or [r["landmark"]]
        en = [a for a in al if a not in bn] or [r["landmark"]]
        out.setdefault(r["dma_id"], {"landmark": r["landmark"], "bn": bn, "en": en, "lat": r["lat"], "lon": r["lon"]})
    return out


def _pick(rng, probs: dict[str, float]) -> str:
    keys = list(probs)
    return keys[rng.choice(len(keys), p=np.array([probs[k] for k in keys]) / sum(probs.values()))]


def _report(rng, dma_id: str, lm: dict, ts: datetime, n: int, category: str | None = None,
            channel: str | None = None, lang: str | None = None, duplicate_of: str | None = None,
            text: str | None = None) -> dict:
    category = category or _pick(rng, CATEGORY_P)
    lang = lang or _pick(rng, LANG_P)
    if text is None:
        tpl = TEMPLATES[category][lang][rng.integers(len(TEMPLATES[category][lang]))]
        bn = lm["bn"][rng.integers(len(lm["bn"]))]
        text = tpl.format(bn=bn, bn_at=bn_locative(bn), en=lm["en"][rng.integers(len(lm["en"]))])
    located = rng.random() < 0.6
    hint = dma_id if rng.random() < 0.6 else None
    return {
        "report_id": f"RPT-G-{dma_id[4:7]}{dma_id[8:]}-{n:04d}",
        "ts": format_ts(ts), "channel": channel or _pick(rng, CHANNEL_P), "text": text,
        "language": LANG_LABEL[lang], "landmark": lm["landmark"], "dma_id_hint": hint,
        "lat": round(lm["lat"] + rng.normal(0, 0.0012), 4) if located else None,
        "lon": round(lm["lon"] + rng.normal(0, 0.0012), 4) if located else None,
        "duplicate_of": duplicate_of, "_category": category, "_dma_id": dma_id,
    }


def build_report_history(conn: sqlite3.Connection) -> tuple[list[dict], list[tuple[str, str, str]]]:
    """Return (report rows, labels[(dma_id, ts, tag)]). Writes nothing."""
    pops = {r["dma_id"]: r["population_est"] or POP_REF for r in conn.execute("SELECT dma_id, population_est FROM dma_master")}
    lms = _aliases(conn)
    rows, labels = [], []
    for dma_id in sorted(pops):
        lm = lms.get(dma_id)
        if lm is None:
            continue
        rng = np.random.default_rng(zlib.crc32(f"{VERSION}:{dma_id}".encode()))
        lam = BASE_PER_DAY * pops[dma_id] / POP_REF
        n = 0
        d = START
        while d < END:
            day0 = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
            for _ in range(rng.poisson(lam)):
                hour = rng.choice(24, p=HOUR_WEIGHTS / HOUR_WEIGHTS.sum())
                n += 1
                rows.append(_report(rng, dma_id, lm, day0 + timedelta(hours=int(hour), minutes=int(rng.integers(60))), n))
            d += timedelta(days=1)
        if dma_id == "DMA-MOT-012":  # corroborated cluster during the generated leak (metrics history 10-13 Nov)
            t0 = datetime(2025, 11, 10, 3, 0, tzinfo=timezone.utc)
            for k in range(9):
                n += 1
                rows.append(_report(rng, dma_id, lm, t0 + timedelta(hours=int(k * 5.5)), n,
                                    category="low_pressure" if k % 3 else "no_water"))
            labels.append((dma_id, format_ts(t0), "report_cluster_corroborated"))
        if dma_id == "DMA-UTT-011":  # viral false alarm, metrics flat
            t0 = datetime(2025, 11, 20, 10, 0, tzinfo=timezone.utc)
            n += 1
            first = _report(rng, dma_id, lm, t0, n, category="no_water", channel="social", lang="bn")
            rows.append(first)
            for k in range(1, 7):
                n += 1
                copy = k % 3 != 0
                rows.append(_report(rng, dma_id, lm, t0 + timedelta(minutes=4 * k), n, category="no_water", channel="social",
                                    lang="bn", duplicate_of=first["report_id"] if copy else None,
                                    text=first["text"] if copy else None))
            labels.append((dma_id, format_ts(t0), "report_cluster_unverified"))
    rows.sort(key=lambda r: (r["ts"], r["report_id"]))
    return rows, labels


def generate_report_history(conn: sqlite3.Connection) -> dict:
    """Validate and store the report history in `report_history`. Returns counts."""
    rows, labels = build_report_history(conn)
    accepted = rejected = 0
    for r in rows:
        clean, reasons = validate_row("citizen_reports", {k: r[k] for k in REPORT_COLUMNS})
        if reasons:  # should never happen; counted so a template bug is visible
            rejected += 1
            continue
        conn.execute(
            f"INSERT OR REPLACE INTO report_history ({', '.join(REPORT_COLUMNS)}, dma_id, category, source)"
            f" VALUES ({', '.join('?' for _ in REPORT_COLUMNS)}, ?, ?, 'generated')",
            [clean.get(c) for c in REPORT_COLUMNS] + [r["_dma_id"], r["_category"]],
        )
        accepted += 1
    for dma_id, ts, tag in labels:
        conn.execute("INSERT INTO validation_labels (dma_id, ts, tag, source) VALUES (?, ?, ?, 'generated_reports')",
                     (dma_id, ts, tag))
    conn.commit()
    return {"accepted": accepted, "rejected": rejected, "clusters": len(labels), "version": VERSION}


def normal_report_rate(conn: sqlite3.Connection, dma_id: str, default: float = 1 / 6) -> float:
    """Usual reports per hour for this DMA: median daily count in the history / 24.
    Falls back to `default` (Role 3's old placeholder) when there is no history."""
    counts = {r[0]: r[1] for r in conn.execute(
        "SELECT substr(ts, 1, 10), COUNT(*) FROM report_history WHERE dma_id = ? GROUP BY substr(ts, 1, 10)", (dma_id,))}
    n_days = (END - START).days
    if not counts:
        return default
    daily = [counts.get((START + timedelta(days=i)).isoformat(), 0) for i in range(n_days)]
    return max(median(daily), 0.5) / 24  # floor: at least one report every 2 days


def normal_report_rates(conn: sqlite3.Connection, default: float = 1 / 6) -> dict[str, float]:
    """normal_report_rate for every DMA: {dma_id: reports per hour}."""
    return {r[0]: normal_report_rate(conn, r[0], default) for r in conn.execute("SELECT dma_id FROM dma_master ORDER BY dma_id")}
