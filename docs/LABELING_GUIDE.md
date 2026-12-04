# Labelling guide - citizen complaint texts (for the teammate who writes the data)

Goal: write short, realistic citizen reports about water, and label what each one says. These texts will be used to
**train and test** a small language model, so quality matters more than speed. All texts are synthetic: do not use
real names, phone numbers or addresses.

## What to write
- Short messages like people post or call in: **3-15 words** each, one message per row.
- Mix the three styles about like real life: **Bangla script**, **Banglish** (Bangla in English letters), **English**.
- Use different wording, spelling and typos. Do not copy the same sentence with one word changed.
- Place names are optional (Dhanmondi 27, Mirpur 10, Beribadh, Jatrabari ...). Some texts should have no place at all.

## The 5 labels (column `label`)
| label | Meaning | Examples |
|---|---|---|
| `no_water` | water is not coming at all | "পানি নেই", "no water since morning", "pani ashe na" |
| `low_pressure` | water comes but weak / slow / little | "চাপ কম", "water comes very slowly", "pani kom ashe" |
| `vague` | a water problem, but unclear which | "help dhanmondi water", "পানির সমস্যা" |
| `waterlogging` | water on the road / drain flooding (NOT a supply problem) | "রাস্তায় জলাবদ্ধতা", "road flooded after rain" |
| `other` | not a water-supply complaint at all, or dirty/smelly water, or both waterlogging and no water in one text | "no electricity", "dry season is coming", "pani moila", "slow internet" |

Write **tricky "other" texts on purpose** (words like *dry, cut, no, slow, less, weak, gone, off* used about something that is
not water) - they are the hardest and most useful.

## How many
| Set | File | Rows | Rule |
|---|---|---|---|
| Training | `data/eval/teammate_train.csv` | about 120-140 | about 25-30 per label, all three styles |
| Check | `data/eval/teammate_dev.csv` | about 25-30 | same mix |
| **Blind test** | `data/eval/teammate_blind.csv` | about 30 | write this one **without looking at** `app/roles/reports/lexicon.py` or `data/eval/complaint_eval.csv` |

If time is short, a smaller total is fine: write the **blind test first**, then training texts. If you cannot write all, tell
Claude the final counts and we use what exists.

## File format
CSV, UTF-8, header row exactly: `text,language,label,note`
- `language`: `bn`, `banglish` or `en`
- `note`: optional (for example "typo on purpose")
- Put text containing a comma inside double quotes.
Use the template `data/eval/teammate_template.csv`.

## Rules
1. Label what the text **means**, not which words it contains.
2. If you are unsure, use `other` and write why in `note`.
3. Do not look at model outputs or the keyword list while labelling the blind set.
4. After writing, re-read each label once. A second person checking 20% of the rows is ideal.
5. Never put real personal data in the texts.
