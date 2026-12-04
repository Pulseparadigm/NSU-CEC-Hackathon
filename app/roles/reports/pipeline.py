"""Task 1 pipeline: clean + detect language + map to DMA for every citizen report.

Run:  python -m app.roles.reports.pipeline [reports.csv ...]
Default input: the baseline reports and the scenario B burst from Data_Pack/.
"""
from __future__ import annotations

import csv
import sys
from dataclasses import dataclass
from pathlib import Path

from .language import detect_language, label_agrees
from .mapping import Gazetteer, Mapping, _float, map_report
from .normalize import clean_text

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "Data_Pack"
DEFAULT_INPUTS = [DATA / "samples" / "citizen_reports.csv",
                  DATA / "scenarios" / "scenario_b_report_flood" / "citizen_reports_burst.csv"]


@dataclass
class CleanedReport:
    report_id: str
    ts: str
    channel: str
    text_raw: str
    text_norm: str
    lang_label: str
    lang_detected: str
    lang_label_wrong: bool
    dma_id: str | None
    map_method: str
    map_confidence: float
    needs_review: bool
    review_reason: str | None
    hint_conflict: bool
    duplicate_of: str
    lat: float | None
    lon: float | None


def default_gazetteer() -> Gazetteer:
    s = DATA / "samples"
    return Gazetteer(s / "landmark_gazetteer.csv", s / "dma_master.csv", s / "dma_boundaries.geojson")


def read_reports(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def clean_report(row: dict, gaz: Gazetteer) -> CleanedReport:
    text = row.get("text", "") or ""
    detected = detect_language(text)
    m: Mapping = map_report(row, gaz)

    num = _float

    return CleanedReport(
        report_id=row["report_id"], ts=row.get("ts") or "", channel=row.get("channel") or "unknown",
        text_raw=text, text_norm=clean_text(text),
        lang_label=row.get("language") or "", lang_detected=detected,
        lang_label_wrong=not label_agrees(row.get("language", ""), detected),
        dma_id=m.dma_id, map_method=m.method, map_confidence=m.confidence,
        needs_review=m.needs_review, review_reason=m.review_reason, hint_conflict=m.conflict,
        duplicate_of=(row.get("duplicate_of") or "").strip(),
        lat=num(row.get("lat")), lon=num(row.get("lon")))


def clean_reports(rows: list[dict], gaz: Gazetteer | None = None) -> list[CleanedReport]:
    gaz = gaz or default_gazetteer()
    return [clean_report(r, gaz) for r in rows]


def _table(reports: list[CleanedReport]) -> str:
    head = f"{'report':<11}{'label':<7}{'detected':<9}{'dma':<13}{'method':<17}{'conf':<5}review"
    lines = [head, "-" * len(head)]
    for r in reports:
        rev = f"YES ({r.review_reason})" if r.needs_review else "no"
        lines.append(f"{r.report_id:<11}{r.lang_label:<7}{r.lang_detected:<9}{(r.dma_id or '-'):<13}"
                     f"{r.map_method:<17}{r.map_confidence:<5.2f}{rev}")
    return "\n".join(lines)


def main(argv: list[str]) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    paths = [Path(a) for a in argv] or DEFAULT_INPUTS
    gaz = default_gazetteer()
    for p in paths:
        reports = clean_reports(read_reports(p), gaz)
        print(f"\n== {p.name}  ({len(reports)} reports)")
        print(_table(reports))
        wrong = sum(r.lang_label_wrong for r in reports)
        print(f"language label disagrees with detection: {wrong} | needs review: {sum(r.needs_review for r in reports)}")


if __name__ == "__main__":
    main(sys.argv[1:])
