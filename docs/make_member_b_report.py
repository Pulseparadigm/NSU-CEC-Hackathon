"""Builds docs/MemberB_Full_Report.pdf  (python docs/make_member_b_report.py).

Written for Member B (and anyone who has to explain B's work to the team or judges).
Only Latin-1 characters are used so the built-in Helvetica font renders everything.
"""
import pathlib

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = str(pathlib.Path(__file__).resolve().parent / "MemberB_Full_Report.pdf")
NAVY, TEAL, GREY, LIGHT, RED = (colors.HexColor(c) for c in ("#12325b", "#0f8b8d", "#5b6770", "#eef3f7", "#b3261e"))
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
MONO = ParagraphStyle("M", parent=B, fontName="Courier", fontSize=8.6, leading=11, backColor=LIGHT, leftIndent=6,
                      borderPadding=4, spaceBefore=3, spaceAfter=5)


def P(t, st=B): return Paragraph(t, st)
def bl(items): return [Paragraph(i, BUL, bulletText="-") for i in items]


def table(rows, widths):
    data = [[Paragraph(str(c), SMB if r == 0 else SM) for c in row] for r, row in enumerate(rows)]
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c5ced6")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                           ("BACKGROUND", (0, 0), (-1, 0), LIGHT)]))
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(GREY)
    canvas.drawString(2 * cm, 1.2 * cm, "NeuraHack 2026 - Member B full report (synthetic data; suspected, needs verification)")
    canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
    canvas.restoreState()


S = []
S += [P("Member B: full report", TITLE),
      P("Water Loss &amp; Leak Prioritization Command Platform - what exists, what I built, what I generated, what went wrong", SUB),
      Spacer(1, 8)]

# ------------------------------------------------------------------ 1
S += [P("1. The project in one paragraph", H1),
      P("A water utility has many DMAs (District Metered Areas). Each hour the system must say <b>which DMAs a crew should look at first, "
        "and why</b>, using meter data, pressure data, work orders and citizen complaints. It must also say how sure it is, explain itself in "
        "English and Bangla, keep working when sensors go stale, and never dispatch a crew on its own. All data is synthetic, so every result "
        "is 'validated on simulation', not on a real network."),
      P("Three people share the work. <b>Member A</b>: data, Role 1 (temporal: meters, night flow) and Role 2 (hydraulic: pressure, sensors, "
        "work orders). <b>Member C</b>: database, API, operator UI, Docker, Prometheus/Grafana monitoring. <b>Member B (my part)</b>: Role 3 "
        "(citizen reports), Role 4 (impact ranking and crew suggestion), the fusion policy, explanations, tuning, and the responsible-design "
        "evidence.")]

# ------------------------------------------------------------------ 2
S += [P("2. What was already there (not mine)", H1),
      table([["Item", "Source", "What it is"],
             ["Data_Pack/", "Organisers", "Synthetic samples: dma_master, dma_metrics, citizen_reports, pressure_events, work_orders, crews, critical_sites, gazetteer, boundaries, 5 scenarios (A-E), schemas, holdout and invalid files. Never edited."],
             ["Problem statement PDF", "Organisers", "Roles 1-4, fusion, explanations, scenarios, responsible-AI expectations."],
             ["Roles 1 and 2", "Member A", "Temporal (robust z-score / CUSUM, billing-artifact vs demand-surge vs loss patterns) and hydraulic (pressure events, sensor freshness, work-order SLA)."],
             ["Ingest, simulator, history", "Member A", "Validation of incoming rows, rejects table, case simulator (app/ingest/simulate.py), generated history."],
             ["Shared database, API, UI", "Member C", "One SQLite layout, FastAPI endpoints, operator UI, audit log, rank_snapshot table, Docker, Prometheus counters, PII-redacting JSON logs."],
             ["Team plan, CLAUDE.md, context/", "Setup", "Task split, hand-off notes and my standing rules (stay on D:, ask before assuming, no zip/pdf in git, cross-platform, Docker)."]],
            [3.4, 2.6, 11])]

# ------------------------------------------------------------------ 3
S += [P("3. What I implemented", H1),
      P("3.1 Role 3 - citizen-report understanding (app/roles/reports/)", H2),
      P("Goal: turn messy Bangla / Banglish / English complaints into one honest signal: 'are real people reporting a supply problem here?'"),
      table([["Step", "What it does", "Example"],
             ["Normalise", "Unicode NFC, Bangla digits to ASCII, fold look-alike letters", "Bangla digits become 0-9; two stored forms of the same word match"],
             ["Language", "Rule-based: Unicode block + Banglish word list (no model)", "'Mirpur 10 e pani kom' -> Banglish; 'Low pressure near line' -> English"],
             ["Place", "Gazetteer + fuzzy match to a DMA (reports are not trusted to carry a DMA)", "A misspelt landmark still maps; 601 of 601 test reports mapped correctly"],
             ["Duplicates", "duplicate_of links (same DMA only) + identical text + TF-IDF character n-gram similarity >= 0.8 inside 30 minutes", "10 reports -> 6 unique messages (echo 0.4)"],
             ["Type", "Bilingual keyword groups that must be NEAR each other (window now 5 words)", "'pani kom' = low pressure; 'dry season' and 'slow internet' stay unclear"],
             ["Burst / location", "Burst test, 400 m split into separate issues, 24 h look-back, live/stale at 6 h; reports older than a finished repair are ignored", "A cluster 700 m apart becomes two issues"],
             ["Score", "(1-exp(-W/3)) x (1-0.5 x echo) x (0.6+0.4 x corroboration) x viral factor; compared with the DMA's usual report rate", "Noisy areas need more reports to stand out"]],
            [2.4, 8.2, 6.4]),
      P("3.2 Role 4 - impact ranker and crew suggestion (app/ranking/)", H2),
      P("Answers 'how much does it matter IF this is real?'. Score = equal weights of <b>impact</b> (critical sites within 400 m: hospital 1.0, clinic 0.8, "
        "school 0.5, plus population), <b>urgency</b> (SLA pressure and work-order age from Role 2) and <b>size</b> (excess loss in kL/day, shown as a "
        "band of +/-30%). Next-step job by pattern: loss -> acoustic survey, billing artifact -> meter audit, reports only -> field verification. "
        "The crew scheduler only <i>suggests</i> a crew ('needs human confirmation'); auto_dispatch is False everywhere."),
      P("3.3 Fusion policy (app/fusion/policy.py)", H2),
      P("A readable rules layer, not a black box:"),
      P("evidence = (0.6 x R1 + 0.2 x R2 + 0.2 x R3) / sum of weights of roles that exist<br/>"
        "priority = evidence x (0.4 + 0.6 x impact)", MONO),
      table([["Rule", "Effect on confidence"],
             ["Pressure feed stale / offline", "capped at 0.6 / 0.35; rank frozen at the last live priority (from the API's rank_snapshot)"],
             ["Roles disagree (conflict)", "minus 0.20"],
             ["A role missing", "minus 0.15 each; fallback ranker (SLA, work-order age, sites) if Role 1 is missing"],
             ["Single-source loss signal", "capped at 0.7"],
             ["Demand surge without loss / leak + surge", "capped at 0.6 / 0.8"],
             ["Citizen reports only (no support from R1/R2)", "capped at 0.6 (decision confirmed by the user)"],
             ["Confidence below 0.5", "review required"],
             ["Billing artifact", "always actionable (meter audit); never auto-dispatch"]],
            [6.5, 10.5]),
      P("3.3.1 Fusion step by step, with real numbers", H2),
      P("Fusion runs once per DMA. It receives the four role outputs, each shaped as {score, confidence, freshness, evidence[], details}, and produces "
        "one queue item. The order is fixed:"),
      *bl(["<b>1. Gather.</b> Collect every evidence line from the roles that exist (nothing is dropped; the explanation quotes them).",
           "<b>2. Combine evidence.</b> Weighted average of the Role 1-3 scores (0.6 / 0.2 / 0.2). A role that is <i>unavailable</i> (crashed or no data clock) "
           "leaves the average and the remaining weights are renormalised; a role that is <i>available but quiet</i> (for example no reports) counts as zero evidence.",
           "<b>3. Combine confidence.</b> The same weighted average, applied to each role's own confidence.",
           "<b>4. Apply consequence.</b> priority = evidence x (0.4 + 0.6 x Role 4). The 0.4 floor means a quiet-but-real leak is never ranked as zero; the 0.6 share lets "
           "a hospital or a large population lift an item.",
           "<b>5. Pattern.</b> Role 1's pattern (physical loss, billing artifact, demand surge, loss + surge, none) selects the next step; reports-only evidence becomes "
           "'report cluster, verify first'.",
           "<b>6. Safety rules</b> adjust confidence (table above), always in the same order, and each one writes a caveat sentence so the screen says why.",
           "<b>7. Freeze.</b> If the pressure feed is stale or offline, the priority is replaced by the last live priority from rank_snapshot (clamped to 0-1) so the rank does not jump.",
           "<b>8. Decide.</b> Confidence below 0.5, a stale/offline feed, a conflict or a missing role set review_required; priority below 0.1 stays on the watch list; "
           "a billing artifact is always actionable (meter audit). Nothing is ever auto-dispatched."]),
      P("<b>Worked example 1 - DMA-GUL-014 (baseline, all four roles present).</b> Role scores: temporal 0.92, hydraulic 0.76, reports 0.324, impact 0.70. "
        "Role confidences: 0.90, 0.85, 0.80.", B),
      P("evidence   = 0.6 x 0.92 + 0.2 x 0.76 + 0.2 x 0.324 = 0.552 + 0.152 + 0.065 = 0.769<br/>"
        "priority   = 0.769 x (0.4 + 0.6 x 0.70) = 0.769 x 0.82 = <b>0.630</b>  (queue shows 0.6304)<br/>"
        "confidence = 0.6 x 0.90 + 0.2 x 0.85 + 0.2 x 0.80 = <b>0.87</b>  (no cap fires: live feed, signals agree)", MONO),
      P("<b>Worked example 2 - DMA-MDP-007 (no citizen reports).</b> Temporal 0.999, hydraulic 0.502, reports 0.0 (role ran, found nothing), impact 0.735.", B),
      P("evidence   = 0.6 x 0.999 + 0.2 x 0.502 + 0.2 x 0.0 = 0.700<br/>"
        "priority   = 0.700 x (0.4 + 0.6 x 0.735) = 0.700 x 0.841 = <b>0.589</b><br/>"
        "confidence = 0.6 x 0.90 + 0.2 x 0.85 + 0.2 x 0.50 = <b>0.81</b>", MONO),
      P("<b>Worked example 3 - scenario C (feeds go stale / offline).</b> When a feed is stale the roles themselves report lower confidence. "
        "GUL-014 (stale, last live 14:32): role confidences fall to 0.50 / 0.50 / 0.80, so confidence = 0.6 x 0.50 + 0.2 x 0.50 + 0.2 x 0.80 = <b>0.56</b>, already below "
        "the 0.60 stale cap, so the cap does not need to bite. The priority is not recomputed: it is held at the last live value 0.63 from rank_snapshot. "
        "MDP-007 (offline, last live 10:05): role confidences 0.50 / 0.25 / 0.50 give 0.45, and the offline cap brings it to <b>0.35</b>; priority held at 0.59. "
        "Both are review_required, with the 'degraded' banner.", B),
      P("<b>Worked example 4 - report flood (scenario B), DMA-DHN-003.</b> Role scores: temporal 0.0, hydraulic 0.165, reports 0.419, impact 0.279. Because reports spike "
        "while night flow and inflow are normal, the 'verify first' rule fires and sets evidence = 0.5 x reports score = 0.5 x 0.419 = 0.210 (reports alone are never "
        "treated as proof).", B),
      P("priority   = 0.210 x (0.4 + 0.6 x 0.279) = 0.210 x 0.567 = <b>0.119</b><br/>"
        "confidence = 0.6 x 0.90 + 0.2 x 0.85 + 0.2 x 0.67 = 0.844; conflict rule -0.20 = 0.644; reports-only cap 0.60 -> <b>0.60</b> (0.64 before the cap)<br/>"
        "result     = 'report cluster, verify first', review_required, next step field verification", MONO),
      P("On screen the factor list shows the base contributions 0.013 + 0.034 + 0.035 and a 'policy adjustment' of +0.037 that names the rule, so the "
        "factors always add up to the priority.", B),
      P("3.3.2 How the fusion weights and thresholds were set (and what 'fine-tuned' honestly means here)", H2),
      P("<b>The weights are not learned.</b> There is no real labelled history of leaks in this synthetic data, so fitting weights to it would only fit our own "
        "simulator. Instead the numbers are a documented judgement, then <b>checked for sensitivity</b> on 600 simulated cases (420 tuning / 180 held-out). "
        "Reasoning for the starting values: Role 1 (metered loss) is the only role that measures water directly, so it carries 0.6; hydraulic evidence and citizen "
        "reports each corroborate, so they get 0.2 each. Impact is not part of 'is it real' - it only scales priority."),
      P("<b>Method.</b> Each case's database and role outputs are computed once; then only the fusion decision is re-run with one constant changed at a time "
        "(about 1 ms per case). A decision counts as right when the pattern, the crew suggestion, review flag and confidence ceiling all match what a good decision "
        "looks like for that kind of case. Safety metrics are counted separately: missed leaks, false alarms and over-certain decisions."),
      P("<b>Adoption rule (confirmed by you):</b> a changed value is adopted only if (1) no safety metric is worse on either half, (2) it gains at least +1.5 points on the "
        "<i>held-out</i> half without being worse on the tuning half, and (3) both neighbouring values are within 1.5 points (a plateau, not a cliff). With 180 held-out "
        "cases one case is 0.56%, so smaller differences are noise."),
      table([["Setting (default)", "What the sweep showed", "Decision"],
             ["Temporal weight (0.6; rest split equally)", "0.4-0.9 give identical decisions (99.3% / 99.4%); only 0.3 hurts: 2.8% missed leaks on the tuning half", "Keep 0.6. The data cannot tell 0.4 from 0.9, so the choice rests on the reasoning above, not on the numbers."],
             ["Report-spike threshold (0.3)", "0.05-0.2 worse (93.9-97.8% held-out); 0.3-0.6 flat at 99.4%; tuning half reaches 100% at 0.4+ but held-out does not move", "Keep 0.3 (gain below the +1.5-point bar)."],
             ["Watch-list threshold (0.1)", "0-0.15 identical; 0.2 starts missing leaks (2.8%); 0.3 misses 17-22%; 0.4 misses ~59%", "Keep 0.1, safely inside the plateau."],
             ["Demand-surge cap (0.6) and loss+surge cap (0.8)", "0.5-0.9 and 0.6-0.9 change nothing", "Policy choice: kept at 'medium' on purpose; the data would allow higher."],
             ["Report-flood policy", "Accept: 13 of 86 floods above 0.6; cap 0.6: 0 and floods stay >= 0.5; penalty 0.3: 73/86 fall below 0.5; penalty 0.4: 86/86", "Cap at 0.6 adopted (confirmed by you). Now 0 over-certain, 99.3% right."],
             ["Fallback ranker weights (0.7 urgency / 0.3 sites)", "Agreement with full fusion 0.884 for urgency weight 0.3-0.9; 0.861 at 1.0", "Keep 0.7 / 0.3."]],
            [4.2, 7.6, 5.2]),
      P("<b>Not tuned on purpose:</b> offline cap 0.35, review-below 0.5, the billing-artifact exception and the 'no auto-dispatch' rule are safety stances, not statistics. "
        "<b>Calibration:</b> expected calibration error is 0.342 because the system is under-confident (it is right 98-100% of the time at stated confidence 0.35-0.74); "
        "that is the safe direction and is mostly caused by the safety caps. <b>Limits:</b> the simulator encodes our own assumptions; this proves the policy is "
        "stable and safe on those assumptions, not that it is optimal on a real network."),
      P("3.4 Explanations and Bangla alert (app/fusion/explain.py)", H2),
      P("English explanation and Bangla alert are filled from stored facts only (nothing invented), with Bangla digits, local UTC+6 time for stale "
        "feeds, and confidence words. The Bangla is labelled 'draft: pending review'. Wording stays at 'suspected / needs verification'."),
      P("3.5 Integration with Member C's API (app/fusion/adapter.py)", H2),
      P("C's API calls build_queue(); my adapter returns items that validate against C's QueueItem contract (factors that sum to the priority, "
        "role statuses ok/down/no_data, suggested crew, explanation_en, alert_bn). Verified end to end: scenarios B, C and E behave correctly."),
      P("3.6 Tuning harness (app/fusion/tuning.py, scripts/tune_fusion.py)", H2),
      P("Runs the policy on 600 simulated cases (420 tuning / 180 held-out) and tries alternative settings. Labels stay in Python only; the harness never "
        "reads ground truth. <b>Adoption rule (confirmed):</b> a change is kept only if (1) no safety metric is worse on either half, (2) it gains "
        ">= 1.5 points on the held-out half and is not worse on the tuning half, (3) it sits on a plateau (both neighbours within 1.5 points)."),
      P("3.7 Documents and evidence", H2),
      P("RESPONSIBLE_DESIGN.md, ROLES_EVIDENCE.md (generated from real runs), TUNING_REPORT.md, MODEL_COMPARISON.md, LABELING_GUIDE.md, "
        "DB_INTEGRATION_PLAN.md (superseded), FOR_MEMBER_A.md, plus the decision log (context/03) and hand-off (context/00).")]

# ------------------------------------------------------------------ 4
S += [P("4. Results", H1),
      table([["Check", "Result"],
             ["Decisions fully right on 600 simulated cases", "99.3% (tuning 99.3%, held-out 99.4%); 4 wrong: SIM-0018 plus 3 quiet days called report_cluster_unverified"],
             ["Missed leaks / false alarms", "0% / 0%"],
             ["Over-certain report floods before the cap", "13 (confidence above 0.6); with the cap on: 0, floods still >= 0.5 and flagged for review"],
             ["Keyword rules on my own 63 labelled texts", "94% -> 97% after the lexicon additions"],
             ["Keyword rules on Member A's 601 generated reports", "78.2% -> 100% (Bangla, Banglish, English all 100%)"],
             ["Keyword rules on A's blind set (30 unseen texts)", "17 of 30 right, Bangla script only 3 of 10: the rules do NOT generalise to unseen wording"],
             ["Automated tests", "475 passed (includes ~134 edge cases + 40 random mixtures + 16 lexicon tests)"]],
            [8, 9]),
      P("Scenario outputs (real API). Baseline: GUL-014 ranks 1 (priority 0.63, confidence 0.87), MDP-007 ranks 2 (0.59, 0.81). Scenario B: DHN-003 "
        "is 'report cluster, verify first' (confidence now capped at 0.60, review required): '10 reports -> 6 unique messages -> 3 kinds of "
        "complaint -> 1 supply issue; 1 unclear report not counted'. Scenario C: GUL-014 stale at 0.56 frozen at 14:32; MDP-007 offline at 0.35 frozen at 10:05; "
        "degraded banner shown.")]

# ------------------------------------------------------------------ 5
S += [P("5. Extra data that was generated", H1),
      table([["Data", "Who / where", "Purpose and honesty label"],
             ["History before 1 Dec 2025", "Member A: data/generated/dma_metrics_history.csv", "Lets Role 1 learn each DMA's normal. Labelled source=generated (docs/DATA_NOTE.md); the UI shows how many rows are generated."],
             ["report_history (601 reports)", "Member A's generator, stored with the true category", "Gives each DMA a usual report rate; also used by me as an independent labelled test of the keyword rules."],
             ["Simulated cases (600)", "Member A's simulator (app/ingest/simulate.py); I use it in tuning", "Seven kinds: leak, billing artifact, demand surge, multi-cause, report flood, stale-sensor leak, normal day. Truth lives only in Python."],
             ["Labelled complaint set (63 texts)", "Me: data/eval/complaint_eval.csv", "Author-written, so optimistic (see blind-set result). Validation only; never feeds ranking."],
             ["Blind set (30 texts)", "Member A: data/eval/teammate_blind.csv (written without seeing the lexicon)", "The honest generalisation test."],
             ["Edge-case dummy data", "Me: tests/test_edge_cases.py", "134 hand-built edge cases + 40 random mixtures through the real ingest (see section 6)."],
             ["Generated reports", "docs/ROLES_EVIDENCE.md, docs/TUNING_REPORT.md", "Produced by scripts from real runs, not hand-typed."]],
            [4, 5.4, 7.6])]

# ------------------------------------------------------------------ 6
S += [P("6. Edge-case testing", H1),
      P("I wrote 134 edge cases plus 40 random mixtures. Every output is checked for: valid QueueItem, values in range, contiguous ranks, no NaN, "
        "no auto-dispatch, safe wording, and no role failing silently. Coverage: odd text (empty, emoji, HTML, SQL-looking, very long, Bangla in two "
        "stored forms), loops of duplicate links, floods of 600 reports, future and ancient timestamps, ambiguous places; zero / huge / missing / duplicate "
        "metrics; work orders, sensors, crews, critical sites; empty or clockless databases; every role switched off."),
      P("<b>Bugs found in my code and fixed (8):</b>"),
      *bl(["a report with no channel or language crashed Role 3",
           "an unreadable report time crashed Role 3",
           "crews with no capacity or shift times crashed scheduling",
           "a missing data clock crashed scheduling and Role 3",
           "a critical site without coordinates crashed Role 4",
           "a rank snapshot outside 0-1 produced an invalid priority",
           "a non-numeric snapshot value crashed fusion",
           "(plus a mislabelled report-rate source)"]),
      P("<b>Found in Member A's code (reported in docs/FOR_MEMBER_A.md, now fixed by her):</b> Role 2 crashed on a NULL pressure_kpa; Role 1 let rows "
        "dated after the data clock influence the decision. She also confirmed what 'field_crew' means (acoustic survey suggested and actionable). Still open: the missed small surge SIM-0018 (Role 1)."),
      P("Limits: a flood of 600 reports takes about 4 seconds; the UI must escape report text because it can contain HTML.")]

# ------------------------------------------------------------------ 7
S += [P("7. Problems faced and how they were handled", H1),
      table([["Problem", "How it was handled"],
             ["GitHub push rejected (token lacks 'workflow' scope)", "Clean branch plan: only push branches whose new commits do not touch .github/workflows (b/integrate -> origin b/integrated); merge anything with workflow files through a pull request on the website."],
             ["zip/pdf files must not be pushed", "*.zip and *.pdf added to .gitignore; this report is generated locally and not committed."],
             ["Everything must stay on D:", "Temp and caches redirected to D:\\Hackathon\\.tmp / .cache; venv inside the project; no Claude memory files."],
             ["Two Bangla spellings of the same word did not match", "Everything normalised to NFC."],
             ["Banglish words that are also English or Bangla words (e.g. 'cap', 'rat', 'tola')", "Shown to the user for confirmation; 'tola' removed; weak words kept weak; nothing assumed."],
             ["Keyword rules looked good (94%) but were self-written", "Checked against A's independent texts (78.2%), added 12 confirmed words and a wider window (100% there), then admitted the blind set shows 17/30: a trained model is needed to generalise."],
             ["Cross-language duplicates and viral copies inflate counts", "Message-level grouping, echo factor, corroboration factor, burst test; a duplicate link across two DMAs is flagged, not merged."],
             ["Over-certain report floods (13 of 600)", "Measured three options (cap 0.6 / penalty 0.3 / penalty 0.4). Cap 0.6 removed all 13 and kept floods visible; the user confirmed it."],
             ["Impossible first adoption rule (needed gains on both halves)", "Replaced by the confirmed rule (held-out gain + safety + plateau)."],
             ["Mis-paired tuning report (tuning vs held-out)", "Evaluate once in case order, then split."],
             ["A wrong claim that no setting changes over-certain decisions", "Made data-driven; temporal weight 0.3 actually changes 3 to 2 on 120 cases."],
             ["Stale or offline sensors made ranks jump", "Rank freeze from the API's rank_snapshot (sanitised to 0..1), clamped; closed cases and fallback ignore it."],
             ["Two database layouts (A's, C's, mine)", "One shared layout from C; A's compatibility views; my adapter passes it through; compat tests."],
             ["Model choice (BanglishBERT weak on English)", "No model downloaded or used without the user's choice. Recommended fine-tuning MuRIL and XLM-R on the same labelled texts, comparing with the rules on a blind set, rules as fallback."],
             ["Test mistakes (baseline reports leaking into isolated tests, \\d matching Bangla digits)", "Fixed the tests, not the code."]],
            [6, 11])]

# ------------------------------------------------------------------ 8
S += [P("8. Where AI is (and is not) used", H1),
      P("The platform ranking uses <b>no trained model</b>: language detection, classification, duplicate grouping (TF-IDF) and fusion are rules or classical "
        "statistics, which keeps every decision explainable. An optional fine-tuned MuRIL text classifier for Role 3 now exists (section 9), wired in as a second opinion, on by default when its weights exist; the rules stay "
        "as the fallback. Other ideas, most to least worthwhile: "
        "assignment optimisation for crews, learned calibration of confidence, a second-opinion anomaly model for Role 1 (Member A), geographic clustering "
        "of reports. LLM-written explanations were rejected as riskier than templates."),
      P("9. Fine-tuned MuRIL: what was added and how it performs", H1),
      P("<b>What was added.</b> google/muril-base-cased (Apache-2.0, about 0.95 GB, covers English and Bengali and was trained on transliterated text) was fine-tuned "
        "on CPU as a 5-class complaint classifier: no_water, low_pressure, vague, waterlogging, other. Files: scripts/make_training_texts.py, "
        "scripts/train_complaint_model.py, scripts/eval_complaint_model.py, app/roles/reports/model_classifier.py, data/eval/complaint_train.csv, "
        "requirements-model.txt. torch and transformers are imported lazily and are not in the Docker image, so the platform runs unchanged without them. "
        "The model is <b>on by default</b> whenever the folder models/muril_complaints/ exists (COMPLAINT_MODEL=off switches it off); a fresh clone or the Docker image has no weights and then uses the keyword rules; "
        "it is wired into Role 3 as a <b>second opinion, on by default when the weights exist</b> (classify_many in model_classifier.py; Role 3 shows which classifier ran in details.classifier). Any model error falls back to the keyword rules. With the pre-fixed 0.5 threshold it changes no label yet, so results are identical with it on or off today."),
      P("<b>Training.</b> 360 texts (72 per label, 120 each in Bangla, Banglish and English), written and labelled by Claude, not real citizens. Run 1 (5 epochs, lr 3e-5) "
        "under-trained: training loss only fell from 1.61 to 1.51 (1.61 is guessing). Run 2 (8 epochs, lr 5e-5) was chosen from the <i>training</i> loss, never from the test score."),
      table([["Blind test: 30 unseen texts", "Right", "Banglish", "Bangla script", "English"],
             ["Keyword rules", "17/30 = 57%", "6/10", "3/10", "8/10"],
             ["MuRIL alone", "24/30 = 80%", "6/10", "8/10", "10/10"],
             ["Hybrid (model if probability >= 0.5, else rules)", "17/30 = 57%", "6/10", "3/10", "8/10"]],
            [6.2, 2.6, 2.2, 3.0, 3.0]),
      table([["Dev set: 63 texts the rules were written from (reference only)", "Right"],
             ["Keyword rules", "61/63 = 97%"], ["MuRIL alone", "51/63 = 81%"], ["Hybrid", "61/63 = 97%"]], [12, 5]),
      P("<b>Reading the results honestly.</b>", B),
      *bl(["On unseen wording MuRIL alone beats the rules (80% vs 57%), mostly in Bangla script (8/10 vs 3/10) and English (10/10 vs 8/10). Banglish is not better (6/10).",
           "On the set the rules were written from the rules win (97% vs 81%), as expected: that set flatters them.",
           "The hybrid rule was fixed before looking at results, and it never uses the model: the model's probabilities are all 0.30-0.34 (five classes, 0.2 is guessing), "
           "below the 0.5 threshold. The model is <b>under-confident, not wrong</b>. Lowering the threshold after seeing the test would be tuning on the test set, so it was not done.",
           "Only 30 blind texts: one text is 3.3 points and the uncertainty on 80% is roughly +/-15 points. Training and test texts were both written by Claude, "
           "so real citizen wording may be harder. This is promising, not proven.",
           "Not yet done: XLM-R base; training on your teammate's real labelled texts; a larger blind set; a hybrid rule fixed from the dev data and scored once on the blind set."]),
      P("<b>Git.</b> Code, training data, scripts and results are in git. The 950 MB weights are not: GitHub rejects files over 100 MB, and models/ is gitignored. "
        "Anyone can rebuild them with python scripts/train_complaint_model.py (about 15 minutes on this laptop's CPU)."),
      P("10. Open items", H1),
      *bl(["User: decide whether to train XLM-R too, and how to share the MuRIL weights (Git LFS / release asset / shared drive).",
           "Teammate: labelled train / dev / blind texts in git (template exists; blind set of 30 now exists from Member A).",
           "Member A: look at SIM-0018 (a small surge on top of a leak that Role 1 still misses).",
           "Member C: merge b/integrated into c/db-unify (or a pull request into main); adapt Dockerfile and requirements if a model is used.",
           "A Bangla reader should review the Bangla alert wording (still marked draft).",
           "Undecided: purging zip/pdf from git history with a force-push."]),
      Spacer(1, 6),
      P("Honest limits: all data is synthetic; accuracy numbers are 'validated on simulation'; the keyword rules do not generalise to unseen wording; "
        "nothing in this system proves a leak - every output is 'suspected, needs verification', and a person decides and dispatches.", SM)]

doc = SimpleDocTemplate(OUT, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm, bottomMargin=2 * cm,
                        title="Member B full report - NeuraHack 2026", author="Member B")
doc.build(S, onFirstPage=footer, onLaterPages=footer)
print("wrote", OUT)
