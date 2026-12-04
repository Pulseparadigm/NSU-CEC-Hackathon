"""Message-level duplicate grouping for Role 3.

Reports are grouped per DMA. Two reports end up in the same message group when:
  1. duplicate_of links them AND both are mapped to the SAME DMA (cross-DMA links are NOT merged and are flagged)
  2. their cleaned text is identical, within the time window
  3. their complaint wording is similar (character n-gram TF-IDF cosine >= threshold), within the time window
Every link records why it was made. Place names are removed before comparing wording, so two
different complaints about the same place do not look alike.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .normalize import tokens

STOP_TOKENS = {"e", "এ", "te", "তে", "ei", "এই", "ta", "টা", "ti", "টি"}


def parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


@dataclass
class Link:
    a: str
    b: str
    reason: str          # duplicate_of | identical_text | similar_text:0.87


@dataclass
class DedupResult:
    groups: list[list[str]]                       # message groups (report ids), each sorted by time
    links: list[Link] = field(default_factory=list)
    cross_dma: list[tuple[str, str]] = field(default_factory=list)       # duplicate_of across DMAs / unmapped
    missing_target: list[tuple[str, str]] = field(default_factory=list)  # duplicate_of points at an unknown id


class _UF:
    def __init__(self, items):
        self.p = {i: i for i in items}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def _wording(text_norm: str, place: set[str]) -> str:
    """Complaint wording only: drop place-name tokens, digits and filler words."""
    return " ".join(t for t in text_norm.split() if t not in place and t not in STOP_TOKENS and not t.isdigit())


def group_messages(reports, all_reports_by_id: dict, place_tokens: dict[str, set[str]],
                   window_minutes: float = 30, sim_threshold: float = 0.8) -> DedupResult:
    """Group `reports` (CleanedReport objects) into message groups.

    `all_reports_by_id` holds every known report (also outside the analysed set) so that
    duplicate_of targets can be checked for their DMA.
    """
    by_id = {r.report_id: r for r in reports}
    times = {r.report_id: parse_ts(r.ts) for r in reports}      # read each timestamp once
    uf = _UF(by_id)
    res = DedupResult(groups=[])
    window = window_minutes * 60

    # 1. duplicate_of: only inside one DMA
    for r in reports:
        if not r.duplicate_of:
            continue
        target = all_reports_by_id.get(r.duplicate_of)
        if target is None:
            res.missing_target.append((r.report_id, r.duplicate_of))
        elif r.dma_id is None or target.dma_id is None or r.dma_id != target.dma_id:
            res.cross_dma.append((r.report_id, r.duplicate_of))
        elif target.report_id in by_id:
            uf.union(r.report_id, target.report_id)
            res.links.append(Link(r.report_id, target.report_id, "duplicate_of"))

    # 2 + 3. identical / similar wording, same DMA, inside the time window
    by_dma: dict[str, list] = {}
    for r in reports:
        if r.dma_id:
            by_dma.setdefault(r.dma_id, []).append(r)
    for dma, rs in by_dma.items():
        place = place_tokens.get(dma, set())
        wording = {r.report_id: _wording(r.text_norm, place) for r in rs}
        sims = _similarities(rs, wording)
        for i, a in enumerate(rs):
            for b in rs[i + 1:]:
                if uf.find(a.report_id) == uf.find(b.report_id):
                    continue
                if abs((times[a.report_id] - times[b.report_id]).total_seconds()) > window:
                    continue
                if a.text_norm == b.text_norm:
                    uf.union(a.report_id, b.report_id)
                    res.links.append(Link(a.report_id, b.report_id, "identical_text"))
                    continue
                s = sims.get((a.report_id, b.report_id), 0.0)
                if s >= sim_threshold:
                    uf.union(a.report_id, b.report_id)
                    res.links.append(Link(a.report_id, b.report_id, f"similar_text:{s:.2f}"))

    groups: dict[str, list[str]] = {}
    for rid in by_id:
        groups.setdefault(uf.find(rid), []).append(rid)
    res.groups = [sorted(g, key=lambda i: times[i]) for g in groups.values()]
    res.groups.sort(key=lambda g: times[g[0]])
    return res


def similarity_matrix(rs, place: set[str]) -> dict[tuple[str, str], float]:
    """Pairwise wording similarity (for tuning / tests)."""
    return _similarities(rs, {r.report_id: _wording(r.text_norm, place) for r in rs})


def _similarities(rs, wording: dict[str, str]) -> dict[tuple[str, str], float]:
    ids = [r.report_id for r in rs if len(wording[r.report_id]) >= 3]
    if len(ids) < 2:
        return {}
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))
    mat = vec.fit_transform([wording[i] for i in ids])
    cos = cosine_similarity(mat)
    return {(ids[i], ids[j]): float(cos[i, j]) for i in range(len(ids)) for j in range(i + 1, len(ids))}
