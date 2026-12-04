"""Builds docs/NeuraHack_2026_Summary.pdf (problem understanding + implementation plan).
Run:  python docs/make_summary.py   (any OS, inside the project venv)
"""
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)
from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon

import pathlib
OUT = str(pathlib.Path(__file__).resolve().parent / "NeuraHack_2026_Summary.pdf")
NAVY, TEAL, GREY, LIGHT, RED, AMBER = (colors.HexColor(c) for c in
    ("#12325b", "#0f8b8d", "#5b6770", "#eef3f7", "#b3261e", "#b26a00"))

ss = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=16,
                    textColor=NAVY, spaceBefore=10, spaceAfter=6, keepWithNext=1)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=11.5,
                    textColor=TEAL, spaceBefore=8, spaceAfter=3, keepWithNext=1)
B = ParagraphStyle("B", parent=ss["BodyText"], fontName="Helvetica", fontSize=9.5, leading=13.2)
SM = ParagraphStyle("SM", parent=B, fontSize=8.4, leading=11)
SMB = ParagraphStyle("SMB", parent=SM, fontName="Helvetica-Bold")
BUL = ParagraphStyle("BUL", parent=B, leftIndent=14, bulletIndent=3, spaceAfter=1.5)
TITLE = ParagraphStyle("T", parent=H1, fontSize=24, leading=28, spaceAfter=2)
SUB = ParagraphStyle("S", parent=B, fontSize=11, textColor=GREY)


def P(t, st=B): return Paragraph(t, st)
def bullets(items): return [Paragraph(i, BUL, bulletText="\u2022") for i in items]


def table(rows, widths, header=True, small=True):
    st = SM if small else B
    data = [[Paragraph(str(c), SMB if (header and r == 0) else st) for c in row]
            for r, row in enumerate(rows)]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1 if header else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c5ced6")),
             ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), LIGHT)]
    t.setStyle(TableStyle(style))
    return t


def box(text, color=TEAL):
    t = Table([[Paragraph(text, B)]], colWidths=[17 * cm])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, color),
                           ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


def arrow(d, x1, y1, x2, y2):
    d.add(Line(x1, y1, x2, y2, strokeColor=GREY, strokeWidth=1.2))
    d.add(Polygon([x2, y2, x2 - 5, y2 + 3, x2 - 5, y2 - 3] if x2 > x1 else
                  [x2, y2, x2 + 3, y2 + 5, x2 - 3, y2 + 5], fillColor=GREY, strokeColor=GREY))


def node(d, x, y, w, h, title, lines, fill):
    d.add(Rect(x, y, w, h, rx=5, ry=5, fillColor=fill, strokeColor=NAVY, strokeWidth=0.8))
    d.add(String(x + w / 2, y + h - 12, title, textAnchor="middle", fontName="Helvetica-Bold",
                 fontSize=8.6, fillColor=colors.black))
    for i, ln in enumerate(lines):
        d.add(String(x + w / 2, y + h - 24 - i * 9.5, ln, textAnchor="middle", fontName="Helvetica",
                     fontSize=7, fillColor=colors.HexColor("#222222")))


def architecture():
    d = Drawing(480, 300)
    c_src, c_role, c_fuse, c_app, c_mon = (colors.HexColor(h) for h in
        ("#dfeaf5", "#d8f0ee", "#fde9c8", "#e6e1f5", "#f1f1f1"))
    # sources
    node(d, 0, 205, 100, 85, "1. INGEST", ["CSV / JSON / scenario", "replay (CLI + API)", "schema validation",
         "bad rows -> reject+log", "BN/EN/Banglish clean-up"], c_src)
    node(d, 0, 100, 100, 85, "DATA STORE", ["SQLite (file on D:)", "dma_metrics (+generated,", "labelled), reports,", "work orders, pressure,",
         "cases + audit log"], c_src)
    # roles
    node(d, 135, 232, 125, 58, "ROLE 1  Temporal / NRW", ["night-flow drift, CUSUM,", "apparent-loss, billing-", "artifact detector"], c_role)
    node(d, 135, 168, 125, 58, "ROLE 2  Hydraulic / stress", ["pressure events, feed", "freshness, WO age, SLA", "(rules + learned weights)"], c_role)
    node(d, 135, 104, 125, 58, "ROLE 3  Citizen reports", ["dedup, cluster, landmark ->", "DMA, BN/EN/Banglish,", "burst vs. corroborated"], c_role)
    node(d, 135, 40, 125, 58, "ROLE 4  Impact ranker", ["critical sites, population,", "NRW kL/day band, crew", "limits (multi-criteria)"], c_role)
    # fusion
    node(d, 290, 130, 95, 120, "5. FUSION POLICY", ["resolves conflicts,", "emits confidence +", "review_required,", "freezes rank on stale", "data, lists alternatives,", "fallback if a role dies"], c_fuse)
    node(d, 290, 40, 95, 70, "RANKED QUEUE", ["factors + caveats", "crew-aware picks", "explanation text"], c_fuse)
    # app / monitoring
    node(d, 410, 170, 70, 120, "6. API + UI", ["FastAPI", "queue, map,", "case view,", "evidence,", "audit export"], c_app)
    node(d, 410, 40, 70, 120, "7. OBSERVE", ["/health /ready", "/metrics", "JSON logs", "fusion + case", "events", "load test"], c_mon)
    for y in (260, 196, 132, 70):
        arrow(d, 100, 245 if y > 200 else 140, 135, y)
    for y in (260, 196, 132, 70):
        arrow(d, 260, y, 290, 190 if y > 100 else 80)
    arrow(d, 385, 190, 410, 230)
    arrow(d, 337, 130, 337, 110)
    arrow(d, 385, 75, 410, 100)
    d.add(Line(50, 205, 50, 185, strokeColor=GREY, strokeWidth=1.2))
    return d


story = []

# ---------------------------------------------------------------- cover
story += [P("NeuraHack 2026 Final", SUB),
          P("Water Loss &amp; Leak Prioritization Command Platform", TITLE),
          P("Problem understanding and implementation plan, in plain words", SUB), Spacer(1, 8),
          table([["Event", "NSUCEC NeuraHack 2026 Final - 7 hours, CPU only"],
                 ["Our job", "Build a working decision-support app for a city water control room"],
                 ["Input we got", "Problem statement PDF + Data_Pack (8 DMAs, 11 sample files, 5 scenarios, 10 schemas)"],
                 ["Prepared", "Python venv on D: with all libraries installed; data and rules read and checked"]],
                [3.2, 13.8], header=False, small=False),
          Spacer(1, 10)]

story += [P("1. The problem in easy words", H1),
          P("A water utility pumps water into the city, but a big share of it is lost before anyone is billed "
            "(leaking pipes, bad joints, broken meters, billing errors). This lost water is called <b>non-revenue water (NRW)</b>. "
            "The city is split into zones called <b>DMAs</b>; for each DMA we know how much water went <i>in</i> and how much was "
            "<i>billed</i>. If a lot more goes in than comes out as billed water, something may be wrong."),
          Spacer(1, 4),
          P("The control room has only a few repair crews, and the signals it sees are messy: night flow creeping up, pressure "
            "alarms, old open work orders, and angry citizen posts that are often copy-pasted. Our platform must answer, "
            "<b>\"which place should the next crew visit first, and how sure are we?\"</b>"),
          Spacer(1, 6),
          box("<b>One-sentence version:</b> read several imperfect data feeds, spot different kinds of loss patterns, combine them "
              "(including when they disagree), rank where to send the limited crews, let a human own each case, "
              "and always admit what is uncertain or out of date."),
          Spacer(1, 6), P("What a good answer must do", H2)]
story += bullets([
    "Watch DMA numbers (night flow, inflow, billed use) and open work orders.",
    "Detect <b>more than one type</b> of problem, with evidence - not just red/green thresholds.",
    "Read citizen reports (Bangla, English, Banglish) <b>without mistaking a viral post for the truth</b>.",
    "Rank what to check first using urgency (SLA), critical sites (clinic, school, hospital) and crew limits.",
    "Combine signals that agree <i>and</i> signals that conflict, and output a confidence or <i>review_required</i>.",
    "Support cases a human owns: assign, acknowledge, escalate, close - with an audit trail.",
    "Stay up and honest when data is late, missing, wrong, or a model fails.",
])
story += [P("What we must NOT do", H2)]
story += bullets([
    "Prove illegal use or accuse anyone of theft; change billing; control valves; auto-dispatch crews.",
    "Show high confidence on stale or missing data.",
    "Use words like \"confirmed theft\". Use: <i>suspected loss, needs verification, unusual pattern</i>.",
])

# ---------------------------------------------------------------- scoring
story += [P("2. How we will be judged (100 points)", H1),
          table([["Area", "Pts", "What wins the points"],
                 ["Intelligence and fusion", "25", "3+ distinct roles that ALL change the rank; a fusion policy that handles conflict; confidence / review_required"],
                 ["Operator app and case workflow", "20", "Ranked queue with visible factors; evidence + explanation; assign -> act -> resolve/escalate with audit"],
                 ["Data ingest and scenarios", "15", "2+ sources; schema validation; bad rows rejected and logged; scenarios B and C replay correctly; extended history labelled"],
                 ["Resilience and safe behavior", "15", "Per-DMA degraded mode on stale data; fallback ranker; human review, no auto-dispatch; safe wording"],
                 ["Deploy, observability, load test", "15", "One-command launch; health + logs/metrics; latency and error numbers"],
                 ["Documentation and understanding", "10", "Operational understanding, architecture + data flow, assumptions, limitations, setup"]],
                [4.6, 1.0, 11.4]),
          Spacer(1, 4),
          box("<b>Takeaway:</b> intelligence + app = 45 points, but 55 points sit in ingest, resilience, deployment and documentation. "
              "A smaller, polished, honest system beats a clever one that cannot be launched or explained.", AMBER)]

# ---------------------------------------------------------------- data
story += [P("3. The data we received", H1),
          table([["File group", "What it is", "Watch out for"],
                 ["dma_master (8 DMAs)", "ID, name, zone, centroid, population, pipe km", "Zone code is NOT an abbreviation of the area (README)"],
                 ["dma_metrics", "Daily inflow, billed use, night flow, quality flag", "Only 4 days for 3 DMAs and 1 day for 5 DMAs - <b>we must extend history</b> and label it generated"],
                 ["citizen_reports", "Text, channel, landmark, hint, lat/lon", "Mixed Bangla/English/Banglish; wrong language labels; missing lat/lon; <i>duplicate_of</i> only on some"],
                 ["work_orders", "Open jobs, type, SLA hours left, assignee", "Missing assignee is the literal string <i>null</i>"],
                 ["pressure_events", "Pressure alarms + sensor feed status", "Feed can go stale or offline (Scenario C)"],
                 ["critical_sites", "Clinics, schools, hospital with coordinates", "Used for impact; only 5 sites"],
                 ["crews", "Crew type, shift, availability, max jobs", "Evening of 2025-12-01: only CREW-N1 free (2 jobs max); N2 busy; day crews off shift"],
                 ["landmark_gazetteer", "Landmark/alias -> DMA (BN/EN/Banglish)", "Incomplete; ambiguous text like \"Mirpur\" alone must go to review, not be guessed"],
                 ["dma_boundaries.geojson", "Polygons for only 2 of 8 DMAs", "Map is optional; use centroids + polygons where present"],
                 ["invalid_ingest.csv", "6 deliberately bad rows", "Negative value, bad timestamp, unknown DMA, unknown flag, non-numeric, empty ID -> reject + log"],
                 ["holdout_injection.csv", "Self-test rows (leak onset vs. negative control)", "Has only night_flow; we must fill other fields. ground_truth_tag is <b>never</b> a model input"]],
                [3.4, 5.2, 8.4]),
          Spacer(1, 6), P("The key patterns hiding in the numbers (I checked them)", H2),
          table([["DMA", "What the rows show", "Meaning"],
                 ["GUL-014", "Night flow 18.2 -> 19.1 -> 19.8 -> 21.5; gap (inflow - billed) 35 -> 42 -> 55 -> 72 kL; 3 reports + open pressure event + old WO-8831 (opened 18 Nov)", "Real leak building. Several independent signals agree."],
                 ["DHN-003", "30 Nov billed jumps 381 -> 521 while inflow stays 391; gap becomes -129; flag billing_batch", "<b>Artifact, not a leak</b> (negative apparent loss is the signature)."],
                 ["MDP-007", "Night flow jumps 15.2 -> 22.8 and inflow +150, billed use flat; earlier heat day (29 Nov) raised billed use and inflow together with night flow flat", "Leak (night flow + gap) vs. earlier heat surge (flat night flow). Scenario D mixes both."],
                 ["JTR-002 (Scen. A)", "Billed 612 vs inflow 462 on 2 Dec", "Billing artifact again; suppress leak alarm, lower confidence."],
                 ["DHN-003 (Scen. B)", "10 near-identical \"no water\" reports in 18 min, but night flow 12.4 and inflow/billed normal", "Report flood without hydraulic proof -> verification first."]],
                [2.6, 8.0, 6.4])]

# ---------------------------------------------------------------- scenarios
story += [P("4. The five scenarios and what the system must do", H1),
          table([["", "Situation", "Expected behavior", "Our response"],
                 ["A", "Billing-cycle consumption spike (JTR-002)", "Tell artifact from real loss; adjust confidence", "Rule: billed up, inflow flat, gap negative -> mark artifact, route to meter audit, leak score down"],
                 ["B", "Many duplicate reports, metrics stable (DHN-003)", "Verification-first; dedup", "Collapse 10 posts to ~3 unique complaints; flag social-media echo; low hydraulic confidence; send verify task, not a repair"],
                 ["C", "Pressure feed stale/offline (GUL-014 stale, MDP-007 offline, DHN-003 live)", "Degraded mode, timestamps, no false certainty", "Keep last readings + original timestamps, add stale flag, cap confidence, freeze rank with banner \"frozen at 14:32\""],
                 ["D", "Heat demand + real leak in MDP-007", "Multi-cause narrative", "Separate demand component (billed + inflow up together) from leak component (night flow + gap); explain both"],
                 ["E", "Work order closed, metrics normalize (GUL-014)", "Close in audit; refresh rank", "Merge update by wo_id, keep owner, log status/time/resolution/notes, ingest new metrics, case drops in rank"]],
                [0.7, 4.1, 4.4, 7.8]),
          Spacer(1, 4),
          box("<b>Demo rule:</b> prepare B and C equally - the judge picks one live, and ties may be broken by replaying both on the "
              "same baseline. Everything must be replayable from one command, from a clean start.", RED)]

# ---------------------------------------------------------------- architecture
story += [P("5. Architecture: ingest -> roles -> fusion -> app -> monitoring", H1),
          architecture(), Spacer(1, 4),
          P("<b>Design choices</b> (kept simple on purpose - judges value clear and demonstrable over exotic):", B)]
story += bullets([
    "<b>Python + FastAPI + SQLite</b>: one process, easy to run offline, easy to load-test. SQLite file lives inside D:\\Hackathon.",
    "<b>UI</b>: static HTML/JS served by FastAPI (no Node on this machine). Map drawn from centroids/polygons as SVG - works offline.",
    "<b>Data clock, not wall clock</b>: the data is from Dec 2025, so the app uses an \"as-of\" time that scenarios advance. "
    "Stale-data logic compares sensor time to this clock.",
    "<b>Everything labelled</b>: generated rows carry <i>source=generated</i>; model and policy versions appear in API responses.",
])

# ---------------------------------------------------------------- roles
story += [P("6. The intelligence roles and the fusion policy", H1),
          table([["Role", "What it does (CPU-friendly)", "Outputs to fusion"],
                 ["1. Temporal / NRW anomaly", "Per-DMA baseline (own history, extended); night-flow z-score + CUSUM drift; apparent loss = inflow - billed; billing-artifact test (billed up, inflow flat, gap negative); demand-surge test (billed + inflow up, night flow flat)", "leak_score, artifact_score, demand_score, evidence (e.g. \"+14% vs baseline\")"],
                 ["2. Hydraulic / stress", "Open pressure events, sensor freshness (live / stale / offline), work-order age and SLA hours; simple rules plus learned weights", "stress_score, freshness_state, WO age/SLA"],
                 ["3. Citizen reports (NLP)", "Normalize Bangla/Banglish/English; dedup via duplicate_of + text/time similarity (TF-IDF cosine); landmark -> DMA via gazetteer with fuzzy aliases; ambiguous text -> review; burst vs. spread detection", "unique_complaints, burst_flag, echo_ratio, dma mapping confidence"],
                 ["4. Impact ranker", "Multi-criteria score (optionally LightGBM-style model trained on generated cases): critical sites within ~400 m, population, NRW kL/day band, SLA pressure, crew type match and capacity", "impact_score, crew constraint fit"],
                 ["5. Explanation (optional)", "Templates filled from stored numbers only (never invents readings); Bangla + English alert text", "evidence text, caveats, alternatives"]],
                [3.3, 9.3, 4.4]),
          Spacer(1, 6), P("Fusion policy: dedicated rules layer (the 25-point item)", H2),
          table([["If the signals look like...", "Fusion decides...", "Confidence / flag"],
                 ["Night flow up + gap widening + reports + old WO + pressure fresh", "Physical leak likely; acoustic survey first (verify before excavation)", "High"],
                 ["Billed up, inflow flat, gap negative, billing_batch flag", "Billing artifact; suppress leak, send to NRW analyst / meter audit", "Leak score down; note false-positive"],
                 ["Reports spike but night flow and inflow flat", "Verification-first; do not raise hydraulic confidence", "Low-medium; review_required"],
                 ["Pressure feed stale or offline", "Freeze rank with timestamp banner; cap confidence; no auto-dispatch", "Capped (stale ~medium, offline low); review_required"],
                 ["Billed + inflow up together, night flow flat", "Demand surge (heat), not a leak", "Medium; narrative says why"],
                 ["Leak signals AND demand surge in the same DMA (Scenario D)", "Multi-cause narrative; separate the two parts", "Medium-high; explain both"],
                 ["A role is down or errors", "Fuse remaining roles, show the gap, switch to fallback ranker", "Lowered + manual review flag"],
                 ["Case closed and metrics normal (Scenario E)", "Close case, refresh rank, keep audit", "Rank drops; shown as recovered"]],
                [6.0, 6.8, 4.2])]

# ---------------------------------------------------------------- ranking + cases
story += [P("7. Ranked queue and case workflow", H1), P("Ranking factors shown next to every queue item", H2)]
story += bullets([
    "<b>Evidence strength</b> (leak vs artifact vs demand) and <b>confidence</b> after fusion.",
    "<b>Impact</b>: critical sites nearby (clinic/school/hospital), population, estimated NRW band in kL/day.",
    "<b>Urgency</b>: work-order age, SLA hours remaining, open pressure event.",
    "<b>Report pressure</b>: unique corroborated complaints, not raw post count.",
    "<b>Feasibility</b>: crew type needed vs. crews on shift. Tonight only CREW-N1 (2 jobs) is free, so only the top 2 acoustic jobs are scheduled; the rest show as \"waiting for crew\".",
    "<b>Freshness penalty</b>: stale or offline data lowers confidence and is shown, not hidden.",
])
story += [P("Each queue item shows (like the example in the problem statement)", H2),
          box("<b>PRIORITY CASE: DMA-GUL-014 | Rank #1</b><br/>Pattern: night-flow uplift + report cluster &nbsp;|&nbsp; "
              "Evidence: night flow +x% vs own baseline; gap widening; unique reports; WO-8831 open 13 days<br/>"
              "Impact: NRW band a-b kL/day; clinic and school nearby &nbsp;|&nbsp; Next step: acoustic crew - verify before excavation<br/>"
              "Caveat: pressure feed delayed (rank frozen at 14:32) &nbsp;|&nbsp; Alternatives considered: meter error, demand surge<br/>"
              "<b>Human decides:</b> dispatch, escalate, or dismiss as false positive."),
          Spacer(1, 6), P("Case workflow (every case has an owner and a status)", H2),
          table([["Status", "Who acts", "Allowed next steps", "Audit record"],
                 ["New (system-suggested)", "Coordinator", "Assign to crew/role, or dismiss as false positive (reason required)", "who, when, reason"],
                 ["Assigned", "Crew lead", "Acknowledge, request info, escalate", "owner, assignee, next step"],
                 ["In progress", "Crew lead", "Add findings, resolve, escalate", "notes, timestamps"],
                 ["Escalated", "Coordinator / engineer", "Reassign, resolve", "escalation reason"],
                 ["Resolved / Closed", "Crew lead / analyst", "Resolution code (e.g. leak_repaired); metrics re-checked; export audit", "closed_at, resolution_code, notes"]],
                [3.4, 3.2, 6.3, 4.1]),
          Spacer(1, 4),
          P("Roles in the UI (may be simplified): <b>Control room coordinator</b> (ranked priorities, assign), "
            "<b>Crew / leak detection lead</b> (why this site, where, update status), "
            "<b>NRW analyst</b> (validate signals, document false positives). "
            "At least one high-priority case must visibly show: sent to whom, who owns it, next step, status.", B)]

# ---------------------------------------------------------------- resilience etc
story += [P("8. Resilience, observability, deployment, load test", H1),
          table([["Condition", "Our behavior (demo at least one; plan to show 3)"],
                 ["Invalid ingest row", "Reject, write to a rejects table + log with reason; rest of file still loads"],
                 ["Stale / offline sensor", "Per-DMA degraded mode, original timestamps kept, confidence capped, rank frozen banner"],
                 ["Model / role failure", "Kill a role (toggle) -> fuse remaining roles, show \"role X unavailable\", fallback ranker, review flag"],
                 ["Low confidence", "Human review required; no auto-dispatch anywhere in the product"],
                 ["DB / cache issue", "Retry, then serve cached snapshot in read-only mode with a visible banner"]],
                [4.2, 12.8]),
          Spacer(1, 4),
          table([["Area", "Plan"],
                 ["Deploy", "Single documented command (run script) plus docker-compose file. <b>Docker is not installed on this machine</b> - see questions below."],
                 ["Observe", "/health and /ready endpoints, /metrics (Prometheus format), structured JSON logs for ingest, fusion and case events; PII redacted"],
                 ["Load test", "Locust against the prioritization API (and ingest) at modest concurrency; report p50/p95 latency and error rate; save the report in docs/"],
                 ["Hygiene", "No hard-coded secrets (.env, gitignored); input validation by JSON schema; synthetic data only"]],
                [2.6, 14.4])]

# ---------------------------------------------------------------- timeline
story += [P("9. Implementation plan for the 7 hours", H1),
          table([["Time", "Work", "Done when"],
                 ["0:00-0:45", "Project skeleton; SQLite schema; <b>ingest + validation</b> for all 8 baseline files; reject/log invalid rows; data generator for extended history (28 days per DMA, labelled)", "invalid_ingest rejected with reasons; baseline loads; history extended"],
                 ["0:45-2:00", "<b>Roles 1-3</b>: temporal/NRW detector (incl. artifact + demand tests), hydraulic/freshness, report NLP (dedup, landmark -> DMA)", "Each role prints scores + evidence for GUL, DHN, MDP, JTR"],
                 ["2:00-3:00", "<b>Impact ranker + fusion policy</b>; crew-constrained scheduling; explanation templates (EN + Bangla sample)", "Ranked queue with factors, confidence, review_required"],
                 ["3:00-4:00", "<b>API + case workflow + audit</b>; scenario replay CLI/API for A-E", "Scenarios B and C replay end to end; WO merge (E) works"],
                 ["4:00-5:15", "<b>Operator UI</b>: queue, DMA map, evidence panel, case actions, degraded banner", "Full flow detect -> explain -> assign -> close in browser"],
                 ["5:15-6:00", "Resilience toggles, /metrics, logs, <b>load test</b>, run script / compose", "Evidence files saved"],
                 ["6:00-7:00", "Docs: architecture, data note, responsible-design note, README; rehearse B and C twice; buffer", "Clean-start rehearsal passes"]],
                [2.1, 9.0, 5.9]),
          Spacer(1, 6),
          box("<b>Cut line if time runs short:</b> keep roles 1-3 + fusion + queue + case workflow + scenarios B/C + one resilience demo. "
              "Drop first: Bangla alert polish, ML model for the ranker (use the multi-criteria score), map polygons, compose file."),
          Spacer(1, 6), P("10. Deliverables checklist (from the problem statement)", H1),
          table([["#", "Deliverable", "#", "Deliverable"],
                 ["1", "Working end-to-end app", "6", "Data note + responsible-design note"],
                 ["2", "Setup / deploy instructions", "7", "Observability evidence"],
                 ["3", "Architecture diagram", "8", "Resilience demonstration"],
                 ["4", "Evidence for 3+ roles + validation", "9", "Load-test method and results"],
                 ["5", "Operator UI (queue, cases, explanations)", "10", "Live demo ready (B and C)"]],
                [0.7, 7.8, 0.7, 7.8]),
          Spacer(1, 6), P("11. Assumptions, risks, honest limitations", H1)]
story += bullets([
    "All data is synthetic; baselines are short, so extended history is <b>generated by us</b> and clearly labelled. Results prove the pipeline, not real-world accuracy.",
    "<i>ground_truth_tag</i> is used only for offline validation, never in ranking.",
    "Landmark matching is a starting point; unmatched or ambiguous reports go to human review.",
    "NRW kL/day is a <b>band</b> with uncertainty, not a precise figure.",
    "Possible false positives we document: billing spikes and heat-driven demand surges.",
    "The system recommends; humans decide. No automatic dispatch, shutoff, or billing change.",
])
story += [P("12. Questions that change the plan", H1)]
story += bullets([
    "<b>Docker:</b> not installed. Docker Desktop stores images on C: by default, which conflicts with your D:-only rule. "
    "Options: (a) run script only, compose file written but untested, (b) install Docker and move its data to D:.",
    "<b>Team and tools:</b> is it just you and me, or do teammates need to run it too? That decides how much setup documentation goes into the README.",
    "<b>Language of the UI/alerts:</b> English UI with a Bangla alert sample (recommended), or fully bilingual?",
])

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                        topMargin=1.8 * cm, bottomMargin=1.8 * cm,
                        title="NeuraHack 2026 - Problem Understanding and Plan",
                        author="Team Pulseparadigm")


def footer(canvas, d):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(GREY)
    canvas.drawString(2 * cm, 1.1 * cm, "NeuraHack 2026 - Water Loss & Leak Prioritization - summary and plan")
    canvas.drawRightString(A4[0] - 2 * cm, 1.1 * cm, f"Page {d.page}")
    canvas.restoreState()


doc.build(story, onFirstPage=footer, onLaterPages=footer)
print("wrote", OUT)
