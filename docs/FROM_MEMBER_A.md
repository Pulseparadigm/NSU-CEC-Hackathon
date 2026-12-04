# From Member A: open items for Member B and Member C

Answer to `docs/FOR_MEMBER_A.md` (Member B) plus everything else still open. Status as of 2026-12-04, checked against
`b/integrated` 86724b8 and `c/db-unify` 29c4e0d (PR #5). The same items were posted on PR #1
(comments 7406798910, 7406873676, 7407395000).

## 0. PR #5 (`c/db-unify` -> `main`) is missing B's and A's latest work
PR #5 has C's new UI, map and multi-worker server, but it was built on the older `c/db-unify`. It does **not** contain:
- A: 4259ae3 (natural Bangla place endings), 664e56a (Role 2 NULL pressure fix), 4ee5510 (`field_crew` definition)
- B: everything on `b/integrated` since the db-unify merge (edge tests, tuning, Bangla alerts, lexicon, case outcomes)

**Suggestion:** before PR #5 is merged, merge `origin/b/integrated` and `origin/a/data-signals` into `c/db-unify`
(or the other way round), so `main` gets everyone's latest work in one step. Details in section 1.

## 1. The branches have split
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
