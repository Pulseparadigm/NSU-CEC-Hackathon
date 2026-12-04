# From Member A: open items for Member B and Member C

Answer to `docs/FOR_MEMBER_A.md` (Member B) plus everything else still open. Status as of 2026-12-04, checked against
`b/integrated` 86724b8 and `c/db-unify` 29c4e0d (PR #5). The same items were posted on PR #1
(comments 7406798910, 7406873676, 7407395000).

## UPDATE: PR #5 is merged, so this is the new plan (checked against `main` cf6ef7a, `b/integrated` 86724b8)

`main` now has C's new UI, map and multi-worker server, plus A's work up to f9c4e3f. It does **not** yet have:
- **A:** 4259ae3 (Bangla place endings), 664e56a (Role 2 NULL pressure fix), 4ee5510 (`field_crew` definition), this file
- **B:** everything on `b/integrated` since the db-unify merge (edge tests, tuning, Bangla alerts, lexicon, case outcomes)

Two merges bring everything into `main`:

### A -> main: PR #3 (`a/data-signals`)
Tested: only `context/03_PLAN_AND_DECISIONS.md` conflicts (an append-only log: keep both sides' lines); **249 passed**.
Member A will resolve that on `a/data-signals`, so PR #3 merges cleanly.

### B -> main: step by step for Member B

**Step 1: bring `main` and A's branch into `b/integrated`**
```bash
git switch b/integrated
git fetch origin
git merge origin/a/data-signals     # no code conflicts
git merge origin/main               # C's new UI (PR #5)
```
Conflicts in the second merge (tested):
| File | What to do |
|---|---|
| `context/00_STATUS_HANDOFF.md`, `context/03_PLAN_AND_DECISIONS.md` | append-only logs: keep both sides' lines |
| `tests/test_api.py` (1 block at the end) | keep **both** blocks: B's case-outcome tests and C's Bangla alert tests |
| `app/ui/app.js` (1 block, the case panel) | take **C's** version (new design). B's only change there was the outcome `<select>`; it now lives in C's resolve modal, see step 2 |

**Step 2: agree on ONE list of case outcomes (B and C)**

This is a real clash, not just a text conflict:
| C's UI offers (`app/ui/app.js` `RESOLUTION`) | B's backend accepts (`app/contracts.py` `CASE_OUTCOMES`) |
|---|---|
| leak_repaired, no_leak_found, billing_artifact_confirmed, meter_fault, duplicate_reports | leak_confirmed, no_leak_found, billing_error, false_alarm |

After the merge, resolving a case from C's UI returns **422 for every choice except `no_leak_found`**. Pick one list and
use it in both places (`CASE_OUTCOMES` and `RESOLUTION`), and in B's tests. Also note that fusion's scenario-E rule
(`_closed_after_repair`) looks for work-order codes ending in `repaired`; that is the work-order table, not cases, so it
is not affected, but keep the naming consistent.

**Step 3: fix the clock in `app/fusion/policy.py` (line 47)**
```python
return temporal.run(conn)          # now: Role 1 falls back to the data clock and can see rows after as_of
return temporal.run(conn, as_of)   # fix
```
Role 1 already ignores `ts > as_of` when it is given the clock (A's test `test_role1_ignores_rows_after_the_clock_it_is_given`).

**Step 4: remove the two `xfail` markers in `tests/test_edge_cases.py`**
Both bugs are fixed (step 1 brings 664e56a, step 3 fixes the clock). The markers are `strict=True`, so the tests now
fail until the markers are removed. Delete line 248 (`... Member A, app/roles/temporal.py ...`) and lines 301-302
(`... Member A, app/roles/hydraulic.py ...`); keep the test functions.

**Step 5: Bangla alert fixes in `app/fusion/explain.py`** (reviewed by Member A, native reader)
```python
# line 107: spelling
... ঘন্টায়")                         ->  ... ঘণ্টায়")
# line 115: the area is already named in the first sentence
out.append(f"{i['dma_id']} এলাকায় রাতের পানির প্রবাহ "   ->  out.append("এখানে রাতের পানির প্রবাহ "
# line 118
"পানির চাহিদা (গরম) বাড়ার পাশাপাশি লিকের সন্দেহও আছে।"  ->  "গরমের কারণে পানির চাহিদা বাড়ার পাশাপাশি লিকের সন্দেহও আছে।"
# line 137: 'তাই' (therefore) only right after the stale-sensor sentence
stale = s.get("status") in ("stale", "offline")
out.append(f"{'তাই ' if stale else ''}এই মূল্যায়নের ওপর আস্থা {BAND_BN[_band(i['confidence'])]}।")
# line 146
"সিদ্ধান্ত মানুষ নেবেন, ..."  ->  "সিদ্ধান্ত দায়িত্বপ্রাপ্ত কর্মকর্তা নেবেন, ..."
# line 14
BN_STATUS = "reviewed by Member A (native Bangla reader)"
```
Two tests in `tests/test_explain.py` check the old wording; update them the same way:
```python
# line 78
assert "চাহিদা (গরম)" in a and ...          ->  assert "গরমের কারণে পানির চাহিদা" in a and ...
# line 159
assert "pending review" in explain.BN_STATUS  ->  assert "reviewed by Member A" in explain.BN_STATUS
```
C's test `test_bangla_alert_present_for_flagged_areas_and_absent_for_normal` checks `"১৭%"` and stays valid.

**Step 6: check, push, PR to main**
```bash
.venv/bin/python -m pytest -q        # all pass, 0 xfailed
git push origin b/integrated         # then open a PR b/integrated -> main
```
Also remove "not defined in her code; to confirm with her" from `docs/TUNING_REPORT.md` (`field_crew` is defined
in `simulate.py`, 4ee5510).

## 0. (superseded: PR #5 is merged) PR #5 was missing B's and A's latest work
PR #5 has C's new UI, map and multi-worker server, but it was built on the older `c/db-unify`. It does **not** contain:
- A: 4259ae3 (natural Bangla place endings), 664e56a (Role 2 NULL pressure fix), 4ee5510 (`field_crew` definition)
- B: everything on `b/integrated` since the db-unify merge (edge tests, tuning, Bangla alerts, lexicon, case outcomes)

**Suggestion:** before PR #5 is merged, merge `origin/b/integrated` and `origin/a/data-signals` into `c/db-unify`
(or the other way round), so `main` gets everyone's latest work in one step. Details in section 1.

## 1. (superseded by the UPDATE above) The branches had split
- `c/db-unify` **cd73f4b** (C, new operator UI, live map, multi-worker server, 20k-dashboard load test) is built on the **old** `c/db-unify`. It does **not** contain B's work since then (edge tests, tuning, Bangla alerts, lexicon, case outcomes) or A's last 3 commits.
- `b/integrated` **86724b8** has B's work, but **not** C's new UI and **not** A's last 2 commits.

**I test-merged all three** (`b/integrated` + `c/db-unify` + `a/data-signals`, with the line-47 fix from item 3):
- Code merges cleanly. Only `context/00_STATUS_HANDOFF.md` and `context/03_PLAN_AND_DECISIONS.md` conflict: keep both sides' lines.
- **467 passed.** The only 2 "failures" are the two `xfail(strict=True)` tests in `tests/test_edge_cases.py` now *passing* because the bugs are fixed. Remove those two markers.
- C's Bangla alert fallback (`app/api/pipeline.py`: `if not it.alert_bn: …`) only runs when fusion's `alert_bn` is empty, so it works alongside B's `explain.py`.

**Suggestion:** B merges `origin/c/db-unify` and `origin/a/data-signals` into `b/integrated`, then the team merges `b/integrated` into `main` for the demo.

## 2. A's commits not merged yet (on `a/data-signals`)
| Commit | What |
|---|---|
| **664e56a** | Role 2 no longer crashes on a pressure event with NULL `pressure_kpa` (B's edge test #1). Evidence text says "pressure value missing"; test added. |
| **4ee5510** | `simulate.py` `EXPECTED`: `field_crew`, `review_required` and `max_confidence` are now defined. B's reading of `field_crew` was right, so `docs/TUNING_REPORT.md` can drop the "to confirm with her" line. |

## 3. One-line fix in `app/fusion/policy.py` (B's edge test #2)
Line 47 calls Role 1 without the clock, so Role 1 falls back to the data clock and can see rows after `as_of`:
```python
return temporal.run(conn)          # now
return temporal.run(conn, as_of)   # fix
```
Role 1 already filters `ts <= as_of` when given the clock (test added on my side).

## 4. Bangla review of `app/fusion/explain.py` (not applied yet)
1. line 107: ঘন্টায় → **ঘণ্টায়** (spelling)
2. line 115: `{dma_id} এলাকায় রাতের…` → **এখানে** রাতের… (area already named)
3. line 118: পানির চাহিদা (গরম) বাড়ার… → **গরমের কারণে** পানির চাহিদা বাড়ার…
4. line 137: keep "তাই" only right after the stale-sensor sentence
5. line 146: সিদ্ধান্ত মানুষ নেবেন → সিদ্ধান্ত **দায়িত্বপ্রাপ্ত কর্মকর্তা** নেবেন

Then `BN_STATUS` → "reviewed by Member A".

## 5. FYI: SIM-0018 (no action)
The only leak-plus-surge miss in both my 140 cases and B's 600: the surge is +6.5 % (billed rose 2.72× its usual spread against the 3× rule). Role 1 still flags the leak and a crew is still sent; only the second cause is missed. Kept on purpose, because lowering the rule doesn't improve the holdout and risks calling normal days a surge.

## 6. Coming from A
A blind test set for Role 3 (`data/eval/teammate_blind.csv`, ~30 human-written reports, written without looking at the lexicon) so we have one honest accuracy number. Note for B: `scripts/eval_complaints.py` expects `expected_kind` / `expected_subtype`, but the guide's format is `text,language,label,note`. I'll convert when I run it.

## 7. Blind test result for Role 3 (`data/eval/teammate_blind.csv`, 30 texts)
Written by Claude for Member A **without looking at** `app/roles/reports/lexicon.py` (so not truly blind; marked
"written by Claude" in the `note` column). 10 bn, 10 banglish, 10 en; 6 per label; 6 "other" traps.
Scored with `app.roles.reports.lexicon.classify` on `main` 78509ee. Label mapping: no_water / low_pressure / vague ->
kind `supply` with the same subtype; waterlogging -> `unclear/waterlogging`; other -> `unclear`, any subtype except waterlogging.

**Rules: 17/30 right (57 %)** (supply vs not: 18/30). By language: en 8/10, banglish 6/10, **bn 3/10**.
By label: other 5/6, waterlogging 5/6, low_pressure 3/6, vague 2/6, no_water 2/6.

Missed (all read as `unclear/no_keyword` unless noted):
- bn: "গতকাল রাত থেকে কলে এক ফোঁটাও পানি আসেনি", "ট্যাংক খালি, সাপ্লাইয়ের লাইন বন্ধ মনে হয়",
  "পানি আসে কিন্তু সুতার মতো সরু ধারা…", "তিনতলায় পানি ওঠেই না, চাপ এত দুর্বল",
  "আমাদের এলাকায় পানি নিয়ে খুব কষ্ট হচ্ছে…", "ওয়াসার পানির অবস্থা খুবই খারাপ"
- bn false alarm: "গ্যাসের চাপ এত কম যে রান্না করা যাচ্ছে না" (gas, not water) -> `supply/low_pressure`
- banglish: "amader bashay 2 din dhore line e kono pani ashtese na", "pani niye ar parchi na…",
  "Mohammadpur e pani er obostha kharap", "brishti r por rasta puro nodi hoye geche"
- en: "Taps completely dry in our building since yesterday", "Water is just trickling out…"

Takeaway: the rules work on the wording they were built from (94 % on `complaint_eval.csv`) but reach **about 57 %
on unseen wording, weakest on Bangla script**. This is the honest number to report, and the case for a small
text model (see `docs/MODEL_COMPARISON.md`) or more lexicon phrases. Do not tune on these 30 texts: they are the
check, not training data. A human-written blind set would be even more reliable.
