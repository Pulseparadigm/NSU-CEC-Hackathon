"""Builds docs/MemberB_Task_Guide.pdf  (python docs/make_member_b_pdf.py)."""
import pathlib
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = str(pathlib.Path(__file__).resolve().parent / "MemberB_Task_Guide.pdf")
NAVY, TEAL, GREY, LIGHT, RED, AMBER = (colors.HexColor(c) for c in
    ("#12325b", "#0f8b8d", "#5b6770", "#eef3f7", "#b3261e", "#b26a00"))
ss = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=15, textColor=NAVY,
                    spaceBefore=10, spaceAfter=5, keepWithNext=1)
H2 = ParagraphStyle("H2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=11, textColor=TEAL,
                    spaceBefore=7, spaceAfter=3, keepWithNext=1)
B = ParagraphStyle("B", parent=ss["BodyText"], fontName="Helvetica", fontSize=9.4, leading=13)
SM = ParagraphStyle("SM", parent=B, fontSize=8.4, leading=11)
SMB = ParagraphStyle("SMB", parent=SM, fontName="Helvetica-Bold")
BUL = ParagraphStyle("BUL", parent=B, leftIndent=14, bulletIndent=3, spaceAfter=1.5)
TITLE = ParagraphStyle("T", parent=H1, fontSize=22, leading=26, spaceAfter=2, keepWithNext=0)
SUB = ParagraphStyle("S", parent=B, fontSize=10.5, textColor=GREY)


def P(t, st=B): return Paragraph(t, st)
def bl(items): return [Paragraph(i, BUL, bulletText="•") for i in items]
def cb(items): return [Paragraph(i, BUL, bulletText="[  ]") for i in items]


def table(rows, widths, header=True):
    data = [[Paragraph(str(c), SMB if (header and r == 0) else SM) for c in row] for r, row in enumerate(rows)]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1 if header else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c5ced6")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    if header: st.append(("BACKGROUND", (0, 0), (-1, 0), LIGHT))
    t.setStyle(TableStyle(st)); return t


def box(text, color=TEAL):
    t = Table([[Paragraph(text, B)]], colWidths=[17 * cm])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, color), ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


s = []
s += [P("NeuraHack 2026 Final", SUB), P("Member B Task Guide", TITLE),
      P("Reports, fusion and ranking - what to build, in what order, and how to know it is done", SUB), Spacer(1, 8),
      table([["Your role", "Member B: citizen reports (Role 3), impact ranker (Role 4), fusion policy, explanations"],
             ["Your folders", "app/roles/reports, app/ranking, app/fusion (plus tests/ for your parts)"],
             ["Score areas you drive", "Intelligence and fusion (25 pts), safe wording and low-confidence behavior (part of 15), your notes (part of 10)"],
             ["You depend on", "Member A: Role 1 (temporal) and Role 2 (hydraulic / freshness) outputs, scenario replay. Member C: API and UI that show your queue"],
             ["Read first", "context/01_PROJECT_BRIEF.md, 02_DATA_NOTES.md, 03_PLAN_AND_DECISIONS.md, docs/TEAM_PLAN.md"]],
            [3.6, 13.4], header=False),
      Spacer(1, 6),
      box("<b>Your job in one sentence:</b> turn messy citizen reports and the other roles' scores into one honest ranked queue - "
          "each item with a confidence, a reason, a next step, and a clear flag when a human must review it."),
      P("Timeline (from the team plan)", H1),
      table([["Time", "Task", "Done when"],
             ["0:00-0:45", "Join the team session: agree DB tables, the role output shape, API endpoints", "app/contracts.py exists; you can code against stubs"],
             ["0:45-1:30", "Task 1: clean reports, map to DMA", "Every sample report maps to a DMA or a review flag"],
             ["1:30-2:15", "Task 2: Role 3 dedup + burst detection", "Scenario B collapses to a few distinct complaints"],
             ["2:15-3:15", "Task 3: Role 4 impact ranker + crew limits", "Score with factor breakdown per DMA"],
             ["3:15-4:15", "Task 4: fusion policy", "B = verification-first; C = capped confidence + frozen rank"],
             ["after fusion", "Task 4b (if time): sensitivity check of weights and caps; calibration on simulated cases (Member A generator, never ground_truth_tag); true rank-freeze snapshot (option b); BanglishBERT fine-tuning once the teammate labelled texts are ready", "Stability table; new weights adopted only if clearly better on held-out cases; model kept only if it beats the rules on the blind set"],
             ["4:15-5:00", "Task 5: explanations + Bangla alert sample", "Each queue item has evidence, caveat, next step"],
             ["5:00-5:45", "Task 6: tests (rules A-E, each role off)", "pytest green"],
             ["5:45-6:15", "Responsible-design note", "docs/RESPONSIBLE_DESIGN.md"],
             ["6:15-7:00", "Rehearse B and C twice; explain the AI in the demo", "Two clean rehearsals"]],
            [2.0, 8.3, 6.7])]

# ---------------------------------------------------------------- task 1
s += [P("Task 1 - Clean reports and map each one to a DMA", H1),
      P("Files: Data_Pack/samples/citizen_reports.csv, landmark_gazetteer.csv, scenarios/scenario_b_report_flood/citizen_reports_burst.csv.")]
s += bl([
    "<b>Normalize text:</b> lowercase English, convert Bangla digits to ASCII (the number 27 in Bangla script -> 27), unify spelling variants "
    "(Beribadh / Beri Bandh / Beribandh), strip punctuation and extra spaces.",
    "<b>Detect language yourself:</b> the label is unreliable. Example: RPT-1010 \"Mirpur 10 e shower e pani kom\" is labelled en but is "
    "Banglish; RPT-1003 is labelled mixed. Use script detection (Bangla letters present?) plus a small Banglish word list (pani, kom, nai, ase).",
    "<b>Map to a DMA, in this order:</b> (1) <i>dma_id_hint</i> if present, (2) gazetteer aliases found in the text, "
    "(3) the <i>landmark</i> column, (4) nearest DMA by lat/lon if present. Record which method was used and a mapping confidence.",
    "<b>Ambiguous or unknown -> review, never guess.</b> Text like \"Mirpur\" alone (two Mirpur DMAs exist: MDP-007 and MDP-019) or a "
    "landmark with no alias match gets <i>dma_id = None</i> and <i>needs_review = True</i>.",
    "<b>Missing lat/lon is normal.</b> Do not drop those reports.",
])
s += [P("Output per report", H2),
      P("<font face='Courier' size=8>report_id, ts, text_norm, lang_detected, dma_id, map_method, map_confidence, needs_review, duplicate_group</font>", B)]

# ---------------------------------------------------------------- task 2
s += [P("Task 2 - Role 3: duplicates, issues and bursts (rules confirmed with you)", H1)]
s += [P("Work through these in order. Every rule below was confirmed by Member B.")]
s += [table([["Step", "Rule"],
             ["1. Location first", "Group all reports by DMA (the landmark helps when present). Never merge reports from different DMAs."],
             ["2. Duplicates", "<b>duplicate_of</b> is trusted only when both reports map to the SAME DMA. If they map to different DMAs: do not merge, flag both for review. "
                               "For the other duplicates, link reports with identical cleaned text, or very similar text (character n-gram TF-IDF cosine, about 0.8, tune on scenario B), "
                               "or the same complaint type in the same DMA very close in time. Record WHY each pair was linked."],
             ["3. Problem type", "A bilingual keyword list (Bangla / English / Banglish) tags each report. Claude drafts the list; a Bangla reader checks it BEFORE it is used. "
                                 "<b>Supply problem</b> = no water, low pressure, or a vague 'help water' (vague counts with LOWER weight). "
                                 "<b>Unclear</b> = waterlogging or mixed reports such as RPT-B-0006 ('waterlogging or no water'): kept separate, not counted as supply evidence."],
             ["4. Issue count", "All supply reports in one DMA = ONE supply issue, shown with a severity breakdown (how many say no water, low pressure, vague)."],
             ["5. Split by distance", "When reports have coordinates, reports in the same DMA more than <b>400 m</b> apart become separate issues (e.g. Road 27 and Road 32 in one DMA = 2 issues). "
                                      "Reports without coordinates stay in the DMA-level group."],
             ["6. Vague location", "If the location is only known to DMA level, the evidence must say so: <i>location is only known to DMA level, so the number of separate leaks is unknown</i>. "
                                   "Next step becomes a survey of the whole DMA, not one street. Also list this limit in the data note."],
             ["7. Burst", "Burst = <b>5 or more reports within 30 minutes</b> in one DMA. Compare also with a normal rate: default <b>1 report per 6 hours per DMA</b>, kept in ONE named config constant "
                          "(placeholder; replace later with Member A's generated history)."]],
            [3.2, 13.8]),
      Spacer(1, 5)]
s += [P("Numbers to compute per DMA", H2),
      table([["Number", "Scenario B (DHN-003) - expected, verify against real output", "Tells you"],
             ["Total reports", "10", "the raw flood"],
             ["Unique messages / echo ratio", "6 / 0.4 (echo = 1 - unique / total)", "how much is copy-paste"],
             ["Supply issues", "1 (at Dhanmondi 27)", "how many real problems"],
             ["Severity breakdown", "6 no water, 2 low pressure, 1 vague", "how bad people say it is"],
             ["Unclear reports", "1 (RPT-B-0006)", "kept out of supply evidence"],
             ["Channels", "3 (social, app, call center)", "whether people reported independently"],
             ["Social share", "80%", "how viral it looks"],
             ["Burst", "yes (10 reports in 18 minutes)", "spike versus normal"]],
            [4.0, 8.0, 5.0]),
      Spacer(1, 5),
      P("<b>Role 3 output</b> uses the shared role shape <font face='Courier' size=8>{dma_id, role, score, evidence, freshness, confidence, as_of}</font>: "
        "score = report-driven suspicion 0-1 (rises with corroboration and burst; cut when the echo ratio is high or most reports are social); "
        "evidence = lines with real numbers; confidence = lowered when many reports are unclear or the DMA mapping was weak. "
        "Reports with no DMA are counted separately, never dropped.", B)]
s += [box("<b>Acceptance check (scenario B):</b> DHN-003 shows burst = yes, ONE supply issue, a high echo ratio, mostly social reports, "
          "RPT-B-0006 kept as unclear, and a modest Role 3 score (the fusion step lowers hydraulic confidence further because the DMA metrics are flat). "
          "Also test: duplicate_of across two DMAs is not merged, two reports 400 m+ apart split into two issues, "
          "a DMA-level-only location carries the 'number of leaks unknown' note.", AMBER)]

# ---------------------------------------------------------------- task 3
s += [P("Task 3 - Role 4: impact ranker with crew limits", H1),
      P("Files: critical_sites.csv, dma_master.csv, work_orders.csv, crews.csv. A multi-criteria score is enough; an ML model is optional.")]
s += [table([["Factor", "How to compute it"],
             ["Critical sites", "Haversine distance from each site to the DMA centroid / report cluster; count clinics, hospitals, schools within about 400 m, weighted (hospital > clinic > school)"],
             ["Population", "population_est from dma_master, scaled 0-1 across DMAs"],
             ["NRW band (kL/day)", "From Role 1: (night flow minus own baseline) x 24 as the centre, with a low-high range. Show it as a band, never a single number"],
             ["SLA and WO age", "sla_hours_remaining (smaller = more urgent) and days open since opened_at (e.g. WO-8831 open since 18 Nov)"],
             ["Feasibility", "Crew type needed vs crews on shift. Tonight only CREW-N1 (acoustic, max 2 jobs) is available; CREW-N2 busy; day crews off shift"]],
            [3.2, 13.8]),
      Spacer(1, 4)]
s += bl([
    "<b>Crew scheduling:</b> pick the top jobs that fit the available crews and their <i>max_jobs_per_shift</i>. With one acoustic crew and 2 jobs, "
    "only the top 2 acoustic jobs are scheduled; every other item shows \"waiting for crew\" with the reason.",
    "<b>Next-step mapping:</b> likely leak -> acoustic survey (verify before excavation); billing artifact -> meter audit / NRW analyst; "
    "reports only -> field verification; stale data -> verify before any dispatch.",
    "<b>Return the factor breakdown</b>, not only the total: the UI must show every ranking factor.",
])

# ---------------------------------------------------------------- task 4
s += [P("Task 4 - Fusion policy (the 25-point piece)", H1),
      P("A dedicated rules layer that takes all role outputs for a DMA and returns one decision. Keep it readable: one function per rule, each logging which rule fired.")]
s += [table([["If the signals look like...", "Fusion decision", "Confidence"],
             ["Night flow up + gap widening + reports + old WO + fresh pressure", "Physical leak likely; acoustic survey first", "High"],
             ["Billed up, inflow flat, gap negative, billing_batch flag (A)", "Billing artifact; suppress leak; meter audit", "Leak score down"],
             ["Reports spike, night flow and inflow flat (B)", "Verification-first; do not raise hydraulic confidence", "Low-medium, review_required"],
             ["Pressure feed stale or offline (C)", "Freeze rank, show last-live timestamp, cap confidence, no auto-dispatch", "Stale: capped medium; offline: capped low; review_required"],
             ["Billed + inflow up together, night flow flat", "Demand surge (heat), not a leak", "Medium"],
             ["Leak signals AND demand surge together (D)", "Multi-cause narrative: separate demand part from leak part", "Medium-high"],
             ["A role is down or errors", "Fuse the remaining roles, list the missing role, use the fallback ranker", "Lowered + review_required"],
             ["Case closed + metrics back to normal (E)", "Close case, refresh rank, keep audit", "Rank drops"]],
            [6.2, 6.4, 4.4]),
      Spacer(1, 4)]
s += [P("Fusion output (return all of these)", H2),
      P("<font face='Courier' size=8>dma_id, pattern, final_score, confidence (0-1), review_required, next_step, caveats[], alternatives[], "
        "roles_used[], roles_missing[], rank_frozen_at, rules_fired[], policy_version</font>", B),
      P("Proposed confidence caps (tune with the team, then freeze): live = no cap, stale = at most 0.6, offline = at most 0.35, "
        "any missing role = minus 0.15, conflicting signals = minus 0.2. Anything under about 0.5 sets <i>review_required</i>. "
        "Nothing in the product dispatches automatically, whatever the confidence.", B),
      P("<b>Fallback ranker:</b> if the main ranker throws an error or a role is off, rank by a simple transparent score "
        "(SLA hours, WO age, critical sites) and set <i>review_required</i> with the note \"fallback ranker in use\".", B)]

# ---------------------------------------------------------------- task 5-6
s += [P("Task 5 - Explanations and safe wording", H1)]
s += bl([
    "Build the text from templates filled with stored numbers only. <b>Never invent a reading.</b> If a number is missing, say it is missing.",
    "Each queue item shows: pattern, evidence (with numbers), impact, next step, caveat, alternatives considered, and what the human still decides.",
    "Words to use: <i>suspected loss, needs verification, unusual pattern</i>. Never: theft, illegal, proof, confirmed culprit.",
    "Add one Bangla alert sample (see section 8 of the problem statement for the style) that names the area, the report count, the night-flow change, "
    "the data-delay caveat, and the safe next step. Ask a Bangla reader on the team to check it.",
])
s += [P("Task 6 - Tests", H1)]
s += cb([
    "Scenario A: artifact detected, leak score down, next step = meter audit.",
    "Scenario B: reports deduped, burst flagged, verification-first, review_required true, hydraulic confidence not raised.",
    "Scenario C: stale and offline DMAs capped, rank frozen with timestamp, review_required true, no dispatch.",
    "Scenario D: narrative lists both leak and demand parts.",
    "Scenario E: closed work order drops the case from the active queue.",
    "Each role switched off in turn: fusion still returns a result and names the missing role.",
    "Ambiguous report (\"Mirpur\" alone) ends in review, not in a DMA.",
    "ground_truth_tag is never read by any of your code (grep for it).",
])

# ---------------------------------------------------------------- demo + rules
s += [P("Your part of the demo (about 3 minutes)", H1)]
s += bl([
    "<b>Scenario B:</b> replay the burst; show 10 posts become a few distinct complaints; point at the echo ratio; show fusion saying "
    "\"verification first\" with low hydraulic confidence and the alternatives considered.",
    "<b>Scenario C:</b> replay the stale feed; show the frozen-rank banner with the last-live time, capped confidence, and review required.",
    "Say plainly what the system does NOT decide: dispatch, shutoff, billing, or any accusation.",
])
s += [P("Working rules", H1)]
s += bl([
    "Use your own branch (b/...), small pull requests, never commit .env or tokens.",
    "Keep code cross-platform: pathlib, relative paths, open files with encoding utf-8 (Bangla text).",
    "Run the app in Docker: docker compose up --build (Docker is installed on the lead machine; teammates install Docker Desktop).",
    "Do not edit anything inside Data_Pack/. Generated data goes to data/ and is labelled source=generated.",
    "If blocked on Member A's outputs, build against stub inputs shaped like the contract and swap in the real ones at the 2-hour sync.",
    "Cut line if time runs short: keep Role 3, the impact score, fusion rules for B and C, and explanations. Drop first: Bangla polish and any ML model.",
])

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
                        bottomMargin=1.8 * cm, title="NeuraHack 2026 - Member B Task Guide")


def footer(c, d):
    c.saveState(); c.setFont("Helvetica", 8); c.setFillColor(GREY)
    c.drawString(2 * cm, 1.1 * cm, "NeuraHack 2026 - Member B Task Guide")
    c.drawRightString(A4[0] - 2 * cm, 1.1 * cm, f"Page {d.page}"); c.restoreState()


doc.build(s, onFirstPage=footer, onLaterPages=footer)
print("wrote", OUT)
