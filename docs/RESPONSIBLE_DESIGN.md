# Responsible design note

Water Loss & Leak Prioritization Command Platform. This note says what the system does and does not decide, how it
stays honest about uncertainty, and where it can be wrong. All data in the project is synthetic.

## 1. What a human always decides
The platform **suggests where to verify first**. It never decides, and it never acts:
- **No automatic dispatch.** Crew suggestions come from a capacity-limited scheduler and every suggestion is marked
  `requires_human_confirmation`. The queue and each item carry `auto_dispatch: false`.
- **No billing or service change, no valve control.** There is no code path that does either.
- **No accusations.** The system never claims illegal use, never names a culprit and never states a loss as proven. It uses
  *suspected loss*, *needs verification* and *unusual pattern*. Tests scan the English and Bangla text of every scenario for
  accusing or "proven" wording.
- Every item lists what the person still decides: send the crew, treat as a false positive, escalate.
- Cases have an owner and a status, and every change is written to an audit log (case workflow, Member C).

## 2. When a person must look: `review_required`
An item is flagged for human review when any of these hold: confidence below 0.5; the pressure feed is stale or offline;
citizen reports are not backed by night-flow or inflow signals; a role is unavailable; the fallback ranker is in use.
The reasons are listed on the item. Low confidence never leads to an automatic action.

## 3. Honest uncertainty
- **Confidence is capped, not hidden:** stale pressure data at most 0.6, offline at most 0.35; each missing role lowers it by 0.15;
  conflicting signals by 0.2. A stale DMA shows its last live time and its rank is frozen at that time.
- **Alternatives are shown:** for each decision the system lists what it considered and why it was not supported (for example
  billing artifact vs physical leak, viral posts vs a real cluster).
- **Estimates are bands:** loss size is shown as a range (+/-30%), never as one exact figure.
- **Explanations use stored numbers only.** A test checks that every number in the English text traces back to a stored value.
  The Bangla alert follows the same rule; its wording is a draft until a Bangla reader has checked it.

## 4. Known false positives and how they are handled
| Situation | What can go wrong | How the system responds |
|---|---|---|
| Billing-cycle consumption spike | looks like a loss because the gap moves | billed up with flat inflow and a negative gap is recognised as an artifact; the leak signal is suppressed and a meter audit is suggested |
| Heat demand surge | raises use and inflow | surge with flat night flow is not a leak; confidence for a surge alone is capped at 0.6; a leak plus a surge is explained as two causes |
| Viral or repeated posts | many reports, no real problem | duplicates are grouped, the echo ratio and social-media share are shown, confidence is lowered, verification comes first |
| Waterlogging posts | confused with "no water" | counted as unclear, not as supply evidence |
| Reports before a repair | keep a closed case alive | reports older than a completed repair are not counted |

## 5. Fairness and bias risks (not fully solved)
- **Reports favour people who post.** Areas with fewer online users or less trust in reporting may be under-represented.
  Mitigation: the strongest signal (night flow against each DMA's own baseline) does not depend on reports; reports can raise
  priority for verification but cannot, alone, produce a high-confidence loss.
- **Impact weighting favours places with critical sites and large populations.** This is intended (clinic, school, hospital) but
  can push smaller neighbourhoods down. The factor breakdown is visible so the control room can override.
- **Language handling:** Banglish and misspelt Bangla can be missed by keyword rules (see `docs/MODEL_COMPARISON.md`).
  Ambiguous place names (for example a bare "Mirpur") go to review and are never guessed.

## 6. Limits of this prototype
- Synthetic data; the history before 1 Dec 2025 is generated and labelled (`docs/DATA_NOTE.md`). Results show the pipeline
  behaves as designed, not accuracy on a real network.
- The 0.6 / 0.2 / 0.2 evidence weights and the confidence caps are judgment defaults, not fitted values (`docs/ROLES_EVIDENCE.md`).
- The keyword classifier was validated on a small labelled set written by its author (94%, optimistic); a blind set is planned.
- Only one crew is on shift in the sample data, so most suggestions show as "waiting for crew".

## 7. Failure behaviour (resilience)
| Failure | Behaviour |
|---|---|
| A role fails or is switched off | the remaining roles are fused, the gap is named, confidence drops, every item needs review |
| The temporal role is missing | fallback ranker (SLA, work-order age, critical sites); patterns show "unknown", never "normal" |
| Fusion raises an error | the API serves its built-in fallback ranker with review required on everything |
| Stale or offline sensor | per-DMA degraded mode, last live time shown, confidence capped |
| Invalid input rows | rejected and logged with the reason (ingest layer, Member A) |

## 8. Privacy
Only synthetic or anonymised identities appear in demos. Citizen report text is used for classification inside the process;
redacting personal data in logs is part of the API layer (Member C) and is listed as a requirement in the problem statement.
