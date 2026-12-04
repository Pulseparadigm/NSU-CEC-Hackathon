"""Explanation templates (English) and the Bangla alert (Member B).

Text is built ONLY from stored numbers in `item["facts"]`, the role evidence and the decision itself. Nothing is
invented: if a number is missing the sentence is left out. Safe wording only: "suspected", "needs verification",
"unusual pattern" (no accusations, no claims of proven facts). The Bangla wording is a DRAFT until a Bangla reader
has checked it. Numbers in the Bangla alert use Bangla digits; DMA ids stay as they are.
"""
from __future__ import annotations

import unicodedata
from datetime import datetime, timedelta
from typing import Any

BN_STATUS = "reviewed by Member A (Bangla reader), 2026-12-04"
_BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
BAND_BN = {"high": "উচ্চ", "medium": "মাঝারি", "low": "কম"}  # উচ্চ / মাঝারি / কম
LOSS_PATTERNS = {"suspected_physical_loss", "suspected_loss_with_demand_surge"}


def bn_digits(value: Any) -> str:
    """Bangla digits for any number or text."""
    return str(value).translate(_BN_DIGITS)


def _g(x: float) -> str:
    return f"{x:g}"


def _band(conf: float) -> str:
    return "high" if conf >= 0.75 else "medium" if conf >= 0.5 else "low"


def _local_hhmm(ts: str | None) -> str | None:
    """UTC timestamp -> Bangladesh local time (UTC+6) as HH:MM."""
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00")) + timedelta(hours=6)
    except ValueError:
        return None
    return dt.strftime("%H:%M")


# ------------------------------------------------------------------ English
def explanation_en(i: dict[str, Any]) -> str:
    f, p = i["facts"], i["pattern"]
    name = f"{i['dma_id']} ({f['dma_name']})" if f.get("dma_name") else i["dma_id"]
    parts: list[str] = []
    nf, base, pct = f.get("night_flow_kl_h"), f.get("night_baseline"), f.get("night_pct")

    if p in LOSS_PATTERNS and nf is not None and base is not None:
        s = (f"{name}: night flow is {_g(nf)} kL/h against this DMA's own baseline of {_g(base)} kL/h "
             f"({'+' if (pct or 0) >= 0 else ''}{pct}%)")
        if f.get("excess_loss_kl_day"):
            s += f", and the apparent loss is about {_g(f['excess_loss_kl_day'])} kL/day above its usual level"
        s += ": a suspected physical loss that needs verification."
        if f.get("nrw_band"):
            s += f" Estimated band {_g(f['nrw_band'][0])}-{_g(f['nrw_band'][1])} kL/day."
        parts.append(s)
        if p == "suspected_loss_with_demand_surge":
            parts.append("A demand surge (heat) is happening at the same time; it raises use but does not explain the rise in night flow.")
    elif p in ("billing_artifact", "demand_surge", "report_driven_suspicion", "resolved"):
        parts.extend(i["narrative"])
    elif p == "unknown":
        parts.append(f"{name}: the loss pattern is unknown because a needed role is unavailable.")
    else:
        parts.append(f"{name}: no unusual loss pattern at the moment.")

    r = f.get("reports")
    if r and p != "report_driven_suspicion":
        parts.append(f"Citizen reports: {r['total']} in the last 24 h ({r['unique']} unique messages), "
                     f"{r['supply_issues']} supply issue(s).")
    if f.get("sites"):
        parts.append("Critical sites within 400 m: " + ", ".join(f"{t} ({d} m)" for t, d in f["sites"]) + ".")
    for wo_id, age, sla in (f.get("work_orders") or [])[:2]:
        parts.append(f"{wo_id} has been open {_g(age)} days" + (f" with {_g(sla)} h of SLA left." if sla is not None and sla > 0
                                                                else (f", SLA overdue by {_g(-sla)} h." if sla is not None else ".")))
    s = f.get("sensor") or {}
    if s.get("status") in ("stale", "offline"):
        parts.append(f"The pressure feed is {s['status']} (last live {s.get('last_live_at')}"
                     + (f", {_g(s['hours_since_live'])} h before the data clock" if s.get("hours_since_live") is not None else "")
                     + "); "
                     + (f"the rank is held at its last live value ({i['priority']:.2f}, snapshot taken {s['snapshot_taken_at']}) "
                        if s.get("held_from_snapshot") else "the rank is frozen at that time ")
                     + f"and confidence is capped at {_g(s['cap'])} (now {i['confidence']:.2f}).")
    if i["next_step"]["text"]:
        parts.append(f"Suggested next step: {i['next_step']['text']}.")
    parts.append(f"Confidence {i['confidence']:.2f}" + ("; human review required." if i["review_required"] else "."))
    parts.append("A person decides whether to send a crew; nothing is dispatched automatically.")
    return " ".join(parts)


# ------------------------------------------------------------------ Bangla alert
def alert_bn(i: dict[str, Any]) -> str | None:
    """Bangla alert for items that need attention; None for quiet or closed DMAs."""
    p, f = i["pattern"], i["facts"]
    if p in ("normal", "resolved", "watch") and not i["review_required"]:
        return None
    area = f"{f['area_bn']} এলাকায় ({i['dma_id']})" if f.get("area_bn") \
        else f"{i['dma_id']} এলাকায়"                 # "<area> এলাকায় (<id>)"
    out: list[str] = []

    r = f.get("reports")
    if r and r.get("total"):
        span = r.get("span_minutes") or 0
        window = (f"গত {bn_digits(max(span, 1))} মিনিটে" if span <= 90
                  else f"গত {bn_digits(-(-span // 60))} ঘণ্টায়")   # গত N মিনিটে / ঘণ্টায়
        out.append(f"{area} {window} পানির সমস্যা নিয়ে "
                   f"{bn_digits(r['total'])}টি অভিযোগ এসেছে "
                   f"({bn_digits(r['unique'])}টি ভিন্ন বার্তা)।")
    elif p != "unknown":
        out.append(f"{area} সম্ভাব্য সমস্যার সংকেত পাওয়া গেছে।")

    if p in LOSS_PATTERNS and f.get("night_pct") is not None:
        out.append(f"এখানে রাতের পানির প্রবাহ "
                   f"স্বাভাবিকের চেয়ে {bn_digits(abs(f['night_pct']))}% বেশি।")
        if p == "suspected_loss_with_demand_surge":
            out.append("গরমের কারণে পানির চাহিদা বাড়ার পাশাপাশি লিকের সন্দেহও আছে।")
    elif p == "billing_artifact":
        out.append("মিটারে খরচ বেড়েছে কিন্তু সরবরাহ অপরিবর্তিত; "
                   "এটি বিলিং ত্রুটির সম্ভাবনা, লিক নয়।")
    elif p == "demand_surge":
        out.append("চাহিদা বেড়েছে; এটি লিকের লক্ষণ নয়।")
    elif p == "report_driven_suspicion":
        out.append("কিন্তু রাতের প্রবাহ ও সরবরাহ স্বাভাবিক আছে; "
                   "আগে মাঠ পর্যায়ে যাচাই জরুরি।")

    s = f.get("sensor") or {}
    after_sensor = s.get("status") in ("stale", "offline")    # "তাই" (so) only makes sense right after this sentence
    if after_sensor:
        hhmm = _local_hhmm(s.get("last_live_at"))
        if hhmm:
            out.append(f"পানির চাপ মাপার সেন্সরের তথ্য {bn_digits(hhmm)} "
                       "(স্থানীয় সময়) থেকে হালনাগাদ হয়নি।")
        else:
            out.append("পানির চাপ মাপার সেন্সরের তথ্য হালনাগাদ নেই।")

    out.append(("তাই " if after_sensor else "") + f"এই মূল্যায়নের ওপর আস্থা {BAND_BN[_band(i['confidence'])]}।")   # তাই এই মূল্যায়নের ওপর আস্থা …

    steps = {"acoustic_survey": "শব্দ শনাক্তকারী যন্ত্র দিয়ে পাইপে লিক আছে কি না যাচাই করতে মাঠে দল পাঠানো",
             "meter_audit": "মিটার যাচাই করা",
             "field_verification": "অভিযোগগুলো মাঠ পর্যায়ে যাচাই করা"}
    job = i["next_step"]["job"]
    if job in steps:
        out.append(f"পরবর্তী নিরাপদ পদক্ষেপ হলো {steps[job]}।")   # পরবর্তী নিরাপদ পদক্ষেপ হলো …
    out.append("এটি সন্দেহ মাত্র; যাচাই প্রয়োজন। "
               "সিদ্ধান্ত দায়িত্বপ্রাপ্ত কর্মকর্তা নেবেন, স্বয়ংক্রিয়ভাবে কিছু পাঠানো হয়নি।")
    return unicodedata.normalize("NFC", " ".join(out))
