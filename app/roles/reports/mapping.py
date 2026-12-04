"""Map a citizen report to a DMA.

Order (first that works wins):
  1. dma_id_hint (if it is a known DMA)       - conflicts with the text are flagged
  2. gazetteer alias found in the text         - exact (word-boundary aware) then fuzzy
  3. landmark column matched against aliases
  4. coordinates: polygon, else nearest centroid (only if clearly closest and near)
Ambiguous or unknown -> dma_id None + needs_review (never guess).
"""
from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from .normalize import fold, has_bangla, tokens

# Bangla case/plural suffixes that attach to a place name ("বেড়িবাধে" = at Beribadh).
# Written unfolded here and folded below so they match folded tokens.
_BN_SUFFIXES_RAW = ["ে", "র", "ের", "য়", "য়ে", "তে",
                    "কে", "এ", "ও", "ই", "টা", "টি",
                    "দের"]
BN_SUFFIXES = {fold(s) for s in _BN_SUFFIXES_RAW} | set(_BN_SUFFIXES_RAW)

FUZZY_MIN_RATIO = 0.88
FUZZY_MIN_LEN = 6
NEAREST_MAX_M = 1200.0       # coordinates only count if within this distance of a centroid
NEAREST_MARGIN = 1.5         # and the next DMA must be at least this many times farther
LOW_CONFIDENCE = 0.6         # below this the report is routed to review


@dataclass
class Mapping:
    dma_id: str | None
    method: str
    confidence: float
    needs_review: bool
    review_reason: str | None = None
    conflict: bool = False
    notes: list[str] = field(default_factory=list)


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class Gazetteer:
    """Alias index built from landmark_gazetteer.csv, dma_master.csv and (optional) polygons."""

    def __init__(self, gazetteer_csv: Path, master_csv: Path, boundaries_geojson: Path | None = None):
        self.centroids: dict[str, tuple[float, float]] = {}
        for r in _read_csv(master_csv):
            self.centroids[r["dma_id"]] = (float(r["centroid_lat"]), float(r["centroid_lon"]))
        self._index_aliases(_read_csv(gazetteer_csv))
        self.polygons = {}
        if boundaries_geojson and Path(boundaries_geojson).exists():
            from shapely.geometry import shape
            data = json.loads(Path(boundaries_geojson).read_text(encoding="utf-8"))
            for ft in data["features"]:
                self.polygons[ft["properties"]["dma_id"]] = shape(ft["geometry"])

    def _index_aliases(self, gazetteer_rows) -> None:
        """Build the alias index from rows with landmark / aliases / dma_id."""
        self.entries: list[tuple[str, str, str]] = []   # (dma_id, compact alias, raw alias)
        seen = set()
        for r in gazetteer_rows:
            names = [r["landmark"]] + [a for a in r["aliases"].split("|") if a.strip()]
            for raw in names:
                compact = "".join(tokens(raw))
                if compact and (r["dma_id"], compact) not in seen:
                    seen.add((r["dma_id"], compact))
                    self.entries.append((r["dma_id"], compact, raw.strip()))

    @classmethod
    def from_connection(cls, conn) -> "Gazetteer":
        """Build from the SQLite database (dma_master, landmark_gazetteer, boundary polygons)."""
        self = cls.__new__(cls)
        self.centroids = {}
        self.polygons = {}
        from shapely.geometry import shape
        for r in conn.execute("SELECT m.dma_id, m.centroid_lat, m.centroid_lon, b.geojson AS boundary_geojson "
                              "FROM dma_master m LEFT JOIN dma_boundaries b ON b.dma_id = m.dma_id"):
            self.centroids[r["dma_id"]] = (float(r["centroid_lat"]), float(r["centroid_lon"]))
            if r["boundary_geojson"]:
                self.polygons[r["dma_id"]] = shape(json.loads(r["boundary_geojson"]))
        self._index_aliases([dict(r) for r in conn.execute("SELECT landmark, aliases, dma_id FROM landmark_gazetteer")])
        return self

    def place_tokens(self, dma_id: str) -> set[str]:
        """Tokens that only name the place (used to compare the complaint wording, not the location)."""
        out: set[str] = set()
        for dma, alias, raw in self.entries:
            if dma == dma_id:
                out.update(tokens(raw))
        return out

    # ------------------------------------------------------------ text matching
    def _exact(self, toks: list[str]) -> set[str]:
        """DMAs whose alias appears in the tokens, respecting token boundaries."""
        compact, spans, pos = "", [], 0
        for t in toks:
            spans.append((pos, pos + len(t)))
            compact += t
            pos += len(t)
        starts = {s for s, _ in spans}
        ends = {e for _, e in spans}
        hits = set()
        for dma, alias, raw in self.entries:
            for m in re.finditer(re.escape(alias), compact):
                s, e = m.start(), m.end()
                if s not in starts:
                    continue
                if e in ends:
                    hits.add(dma)
                    break
                if has_bangla(alias):  # allow a Bangla suffix on the same token
                    tok_end = next((te for ts, te in spans if ts < e < te), None)
                    if tok_end is not None and compact[e:tok_end] in BN_SUFFIXES:
                        hits.add(dma)
                        break
        return hits

    def _fuzzy(self, toks: list[str]) -> set[str]:
        """Typo-tolerant match on windows of 1-3 tokens; returns DMAs within 0.03 of the best score."""
        best: dict[str, float] = {}
        for i in range(len(toks)):
            for j in range(i + 1, min(i + 3, len(toks)) + 1):
                w = "".join(toks[i:j])
                if len(w) < 5 or w.isdigit():
                    continue
                for dma, alias, raw in self.entries:
                    if len(alias) < FUZZY_MIN_LEN:
                        continue
                    r = SequenceMatcher(None, w, alias).ratio()
                    if r >= FUZZY_MIN_RATIO and r > best.get(dma, 0):
                        best[dma] = r
        if not best:
            return set()
        top = max(best.values())
        return {d for d, r in best.items() if r >= top - 0.03}

    def _ambiguous_stem(self, toks: list[str]) -> bool:
        """A bare word like 'Mirpur' that is the start of aliases of 2+ different DMAs."""
        for t in toks:
            if len(t) < 4 or t.isdigit():
                continue
            dmas = {d for d, alias, raw in self.entries if alias != t and alias.startswith(t)}
            if len(dmas) >= 2:
                return True
        return False

    def find_in_text(self, text: str) -> tuple[set[str], str]:
        """Return (dma set, 'exact'|'fuzzy'|'none')."""
        toks = tokens(text)
        if not toks:
            return set(), "none"
        exact = self._exact(toks)
        if exact:
            return exact, "exact"
        fuzzy = self._fuzzy(toks)
        if fuzzy:
            return fuzzy, "fuzzy"
        return set(), "none"

    # ------------------------------------------------------------ coordinates
    def from_coordinates(self, lat: float, lon: float) -> tuple[str | None, str, float]:
        from shapely.geometry import Point
        pt = Point(lon, lat)
        for dma, poly in self.polygons.items():
            if poly.contains(pt):
                return dma, "polygon", 0.65
        dists = sorted((haversine_m(lat, lon, c[0], c[1]), d) for d, c in self.centroids.items())
        (d1, n1), (d2, _) = dists[0], dists[1]
        if d1 <= NEAREST_MAX_M and d2 >= d1 * NEAREST_MARGIN:
            return n1, "nearest_centroid", 0.5
        return None, "none", 0.0


def _float(v) -> float | None:
    """Float or None for missing / empty / non-numeric values (None, '', 'abc')."""
    if v is None or str(v).strip() == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def map_report(row: dict, gaz: Gazetteer) -> Mapping:
    """Map one report row (dict with text, landmark, dma_id_hint, lat, lon) to a DMA."""
    text = row.get("text", "") or ""
    hint = (row.get("dma_id_hint") or "").strip()
    landmark = (row.get("landmark") or "").strip()
    lat, lon = _float(row.get("lat")), _float(row.get("lon"))
    notes: list[str] = []

    text_dmas, text_kind = gaz.find_in_text(text)

    if hint and hint not in gaz.centroids:
        notes.append(f"unknown_hint:{hint}")
        hint = ""

    def done(dma, method, conf, reason=None, conflict=False):
        review = reason is not None or dma is None or conf < LOW_CONFIDENCE
        if review and reason is None:
            reason = "no_location" if dma is None else "low_confidence"
        return Mapping(dma, method, conf, review, reason, conflict, notes)

    # 1. hint
    if hint:
        if text_kind == "exact" and len(text_dmas) == 1 and hint not in text_dmas:
            other = next(iter(text_dmas))
            return done(hint, "hint", 0.55, f"hint_conflicts_with_text:{other}", True)
        if text_kind == "exact" and hint in text_dmas:
            return done(hint, "hint+text", 0.97)
        return done(hint, "hint", 0.95)

    # 2. text alias
    if text_dmas:
        if len(text_dmas) > 1:
            return done(None, "text_alias", 0.0, "ambiguous_text:" + "|".join(sorted(text_dmas)))
        dma = next(iter(text_dmas))
        return done(dma, "text_alias" if text_kind == "exact" else "text_alias_fuzzy",
                    0.90 if text_kind == "exact" else 0.70)
    if gaz._ambiguous_stem(tokens(text)):
        return done(None, "text_alias", 0.0, "ambiguous_text:place name matches several DMAs")

    # 3. landmark column
    if landmark:
        lm_dmas, kind = gaz.find_in_text(landmark)
        if len(lm_dmas) == 1 and kind == "exact":
            return done(next(iter(lm_dmas)), "landmark_column", 0.80)
        notes.append("landmark_no_match")

    # 4. coordinates
    if lat is not None and lon is not None:
        dma, method, conf = gaz.from_coordinates(lat, lon)
        if dma:
            return done(dma, method, conf)
        notes.append("coordinates_not_close_to_any_dma")

    return done(None, "none", 0.0, "no_location")
