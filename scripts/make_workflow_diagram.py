"""Write docs/workflow_diagram.svg and .png: the presentation workflow (who built what, where a human decides).

Run:  python scripts/make_workflow_diagram.py     (PNG needs PyMuPDF: pip install pymupdf)
"""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
W, H = 1500, 690
COL = {"A": ("#d8f0ed", "#2a9d8f"), "B": ("#dde7fb", "#3b6fd4"), "C": ("#fbe6d3", "#e07b2a"), "H": ("#f3e3f7", "#9b4fb3")}
out: list[str] = []


def box(x, y, w, h, who, title, lines, dash=False, tsize=17):
    fill, stroke = COL[who]
    d = ' stroke-dasharray="7 5"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="2.5"{d}/>')
    out.append(f'<text x="{x + w / 2}" y="{y + 26}" text-anchor="middle" font-size="{tsize}" font-weight="700" fill="#222">{escape(title)}</text>')
    for i, ln in enumerate(lines):
        out.append(f'<text x="{x + w / 2}" y="{y + 52 + i * 20}" text-anchor="middle" font-size="13.5" fill="#333">{escape(ln)}</text>')


def head(x, y, direction, color="#555"):
    """Triangle arrowhead with its tip at (x, y); direction 'r' (right) or 'u' (up)."""
    pts = {"r": f"{x},{y} {x - 13},{y - 7} {x - 13},{y + 7}", "u": f"{x},{y} {x - 7},{y + 13} {x + 7},{y + 13}"}[direction]
    out.append(f'<polygon points="{pts}" fill="{color}"/>')


def arrow(x1, y1, x2, y2, color="#555"):
    out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2 - 10}" y2="{y2}" stroke="{color}" stroke-width="2.5"/>')
    head(x2, y2, "r", color)


out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Segoe UI, Arial, sans-serif">')
out.append(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')
out.append(f'<text x="{W / 2}" y="42" text-anchor="middle" font-size="27" font-weight="700" fill="#111">Water Loss &amp; Leak Prioritization: how the system works</text>')
out.append(f'<text x="{W / 2}" y="68" text-anchor="middle" font-size="15" fill="#555">Suggests where to verify first. A person decides every action: nothing is dispatched, billed or switched automatically.</text>')

X = [25 + i * 210 for i in range(7)]
BW, Y0, BH = 190, 110, 330
# stage numbers
for i, t in enumerate(["1  DATA IN", "2  CHECK & STORE", "3  FOUR ROLES SCORE", "4  FUSION DECIDES", "5  OPERATOR APP", "6  HUMAN ACTS", "7  OUTCOME"]):
    out.append(f'<text x="{X[i] + BW / 2}" y="{Y0 - 10}" text-anchor="middle" font-size="13" font-weight="700" fill="#777">{t}</text>')

box(X[0], Y0, BW, BH, "A", "Data in", ["8 CSV files + map", "meters, reports,", "work orders, pressure,", "critical sites, crews", "", "Scenarios A-E", "replay later events:", "billing spike, report", "flood, stale sensor,", "heat + leak, case closed"])
box(X[1], Y0, BW, BH, "A", "Check & store", ["Schema validation", "", "6 bad rows rejected", "and logged, e.g.", "-50.0 consumption,", "unknown DMA-XXX-999", "", "28-day history per", "area (marked", "generated)", "", "One shared database"])

# roles container
out.append(f'<rect x="{X[2]}" y="{Y0}" width="{BW}" height="{BH}" rx="12" fill="#fafafa" stroke="#999" stroke-width="2"/>')
roles = [("A", "Role 1 Temporal", ["night flow vs own", "baseline, billing", "artifact, surge"]),
         ("A", "Role 2 Hydraulic", ["sensor fresh/stale,", "work-order age, SLA"]),
         ("B", "Role 3 Reports", ["clean, dedupe, burst", "(rules; MuRIL optional)"]),
         ("B", "Role 4 Impact", ["people, clinics,", "schools within 400 m"])]
yy = Y0 + 6
for who, t, ls in roles:
    h = 34 + 17 * len(ls) + 4
    fill, stroke = COL[who]
    out.append(f'<rect x="{X[2] + 8}" y="{yy}" width="{BW - 16}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
    out.append(f'<text x="{X[2] + BW / 2}" y="{yy + 20}" text-anchor="middle" font-size="14.5" font-weight="700" fill="#222">{t}</text>')
    for i, ln in enumerate(ls):
        out.append(f'<text x="{X[2] + BW / 2}" y="{yy + 38 + i * 16}" text-anchor="middle" font-size="12.5" fill="#333">{escape(ln)}</text>')
    yy += h + 4

box(X[3], Y0, BW, BH, "B", "Fusion policy", ["Combines the roles:", "evidence = 60% R1", "+ 20% R2 + 20% R3,", "scaled by impact (R4)", "", "Safety caps:", "reports only <= 0.6", "stale sensor <= 0.6", "offline sensor <= 0.35", "role down: -0.15 and a", "fallback ranker", "", "Output: priority,", "confidence, review flag"])
box(X[4], Y0, BW, BH, "C", "Operator app", ["Ranked queue with", "visible factors", "", "Evidence + English", "explanation + Bangla", "alert, e.g. night flow", "21.5 vs 18.3 kL/h (+17%)", "", "Map, degraded-mode", "banner when data is", "stale or a role is down", "", "Wording: suspected", "loss, needs verification"])
box(X[5], Y0, BW, BH, "H", "A person decides", ["Open a case with an", "owner", "", "assign > acknowledge >", "in progress > resolve", "> close (or escalate)", "", "Crew suggestions need", "human confirmation", "", "Every step is written", "to the audit trail", "(CSV export)"])
box(X[6], Y0, BW, BH, "B", "Outcome = a label", ["Resolve needs one of:", "leak_confirmed", "no_leak_found", "billing_error", "false_alarm", "", "Scores at alert time", "are saved with it", "", "GET /outcomes gives", "labelled rows, later", "used to check or refit", "the weights"])

for i in range(6):
    arrow(X[i] + BW + 2, Y0 + BH / 2, X[i + 1] - 2, Y0 + BH / 2)

# feedback loop
out.append(f'<path d="M {X[6] + BW / 2} {Y0 + BH + 4} V {Y0 + BH + 52} H {X[3] + BW / 2} V {Y0 + BH + 20}" fill="none" stroke="#9b4fb3" stroke-width="2.5" stroke-dasharray="7 5"/>')
head(X[3] + BW / 2, Y0 + BH + 6, "u", "#9b4fb3")
out.append(f'<text x="{(X[3] + X[6] + BW) / 2}" y="{Y0 + BH + 46}" text-anchor="middle" font-size="13.5" fill="#7a2f95" font-weight="600">learning loop: confirmed outcomes show whether the rules and weights were right</text>')

# monitoring bar
by = Y0 + BH + 78
fill, stroke = COL["C"]
out.append(f'<rect x="25" y="{by}" width="{W - 50}" height="74" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="2.5"/>')
out.append(f'<text x="{W / 2}" y="{by + 27}" text-anchor="middle" font-size="17" font-weight="700" fill="#222">Runs and is watched all the time</text>')
out.append(f'<text x="{W / 2}" y="{by + 52}" text-anchor="middle" font-size="14" fill="#333">docker compose up --build  |  health and readiness checks  |  JSON logs with personal data hidden  |  Prometheus metrics + Grafana  |  load test: 0 failures at 200 users</text>')

# legend
lx, ly = 25, H - 34
out.append(f'<text x="{lx}" y="{ly + 4}" font-size="14" font-weight="700" fill="#333">Built by:</text>')
for i, (k, name) in enumerate([("A", "Roza (A): data and signals"), ("B", "Sakib (B): reports, fusion, ranking"), ("C", "Ayasha (C): app and operations"), ("H", "Human decision")]):
    x = lx + 85 + i * 310
    out.append(f'<rect x="{x}" y="{ly - 10}" width="22" height="22" rx="5" fill="{COL[k][0]}" stroke="{COL[k][1]}" stroke-width="2.5"/>')
    out.append(f'<text x="{x + 30}" y="{ly + 6}" font-size="14" fill="#333">{name}</text>')
out.append('</svg>')

svg = ROOT / "docs" / "workflow_diagram.svg"
svg.write_text("\n".join(out), encoding="utf-8")
print("wrote", svg.relative_to(ROOT))
try:
    import pymupdf
    doc = pymupdf.open(str(svg))
    pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(2, 2))
    png = ROOT / "docs" / "workflow_diagram.png"
    pix.save(str(png))
    print("wrote", png.relative_to(ROOT))
except Exception as e:  # PNG is optional
    print("PNG skipped:", e)
