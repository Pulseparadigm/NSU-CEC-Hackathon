# Model comparison for Role 3 (citizen reports) - for Member B to decide

Status: **no model is downloaded, installed or used.** This page only compares candidates so a human can choose.
Facts marked *(verified)* were read from the model's Hugging Face page / API on 2026-12-04. Anything marked
*(not verified)* is from memory and must be checked before relying on it.

## What a model would do here
A small embedding model would be a **second opinion** next to the keyword rules: compare each report with example
phrases per complaint type (no water, low pressure, vague, waterlogging) and vote. Rules stay as the fallback; if
rules and model disagree the report is flagged for review. The problem statement allows "small text models" on CPU
and requires a fallback if a model is unavailable.

## Candidates (all facts verified unless marked)
| Model | Licence | Bengali listed? | Weight file | Type | Notes |
|---|---|---|---|---|---|
| `intfloat/multilingual-e5-small` | MIT | **yes** (language tags) | 470,641,600 bytes (~0.47 GB) | sentence embedding | 384 dims, 12 layers, max 512 tokens; inputs need the prefix `query: `; card warns low-resource languages "may see performance degradation" |
| `intfloat/multilingual-e5-base` | MIT | **yes** | 1,112,201,288 bytes (~1.1 GB) | sentence embedding | bigger sibling of the above; embedding size *(not verified)* |
| `sentence-transformers/LaBSE` | Apache-2.0 | **yes** | 1,883,734,344 bytes (~1.9 GB) | sentence embedding | 470.9 M parameters; largest option |
| `google/muril-base-cased` | Apache-2.0 | **yes** (17 Indian languages incl. Bengali) | 953,477,430 bytes (~0.95 GB) | **masked language model**, not an embedding model | card says it was "trained on transliterated data as well" (relevant to Banglish) but recommends fine-tuning; raw embeddings are untested for our task |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | Apache-2.0 | **no** (not in its 50-language list) | 470,641,600 bytes (~0.47 GB) | sentence embedding | 117.7 M parameters; **not recommended** because Bengali is missing |

## Not verified (must be measured, not assumed)
- How well **any** of them handles **Banglish** (Bangla in English letters). This is the biggest unknown.
- Speed per report on this CPU, and memory use.
- How much the Docker image grows (the model files above plus PyTorch).
- Whether the hackathon organisers allow pretrained downloaded models beyond what the PDF says (the PDF does not forbid them).

## How to compare fairly (proposal)
1. Score on `data/eval/complaint_eval.csv` using `scripts/eval_complaints.py`: rules only, each model, and rules + model.
2. Report accuracy overall **and per language** (bn / en / banglish), plus seconds per report and size on disk.
3. Keep a **blind set**: a teammate writes about 30 new short reports without looking at the keyword list, and the
   comparison is repeated on those. (The current set was written by Claude together with the rules, so it flatters them.)
4. Choose the model only if it beats the rules on the blind set, especially on Banglish; otherwise keep rules only and
   say so honestly in the documentation.

## Current baseline (rules only, no model)
63 labelled texts: **94%** correct (kind and subtype); bn 89%, en 97%, banglish 93%. The 4 misses are texts built to
need meaning, not words (E19, E24, E27, E34). **Caveat:** the rules and this test set were written by the same author,
so 94% is optimistic; expect lower on a blind set.

## More candidates (added after Member B asked about XLM-R and others; verified 2026-12-04 unless marked)
| Model | Licence | Bengali listed? | Weight file | Type | Notes |
|---|---|---|---|---|---|
| `FacebookAI/xlm-roberta-base` | MIT | **yes** (93 language codes) | 1,115,567,652 bytes (~1.1 GB) | **masked language model** | needs fine-tuning for our task; we have far too few labels. The E5 models above already start from the XLM-R family and are trained for sentence similarity, so raw XLM-R adds little |
| `BAAI/bge-m3` | MIT | language tags **not shown** on its page (multilingual support is *not verified*) | 2,271,145,830 bytes (~2.3 GB) | sentence embedding | largest embedding option; heavy for CPU and Docker |
| `csebuetnlp/banglabert` | **cc-by-nc-sa-4.0 (non-commercial)** | Bangla only (tag `bn`) | 442,560,329 bytes (~0.44 GB) | ELECTRA discriminator, "for finetuning" | no mention of romanized Bangla (Banglish) on its card; needs fine-tuning; non-commercial licence |
| `csebuetnlp/banglishbert` | **cc-by-nc-sa-4.0 (non-commercial)** | tags `bn`, `en` | not checked | same family, pretrained, "for finetuning" | whether it understands romanized Bangla is *not verified* |
| `MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7` | MIT | **yes** (`bn` among 26 listed languages) | not checked (*size not verified*) | **zero-shot classification** | no training or seed phrases needed: it scores a text against labels such as "there is no water"; likely slower per report (one pass per label) |

## Which ones can run WITHOUT training data
- Ready to use as they are: `multilingual-e5-small/base`, `LaBSE`, `bge-m3` (embeddings compared with example phrases) and the `mDeBERTa` zero-shot classifier.
- Would need fine-tuning (we have about 63 labels, not enough): `XLM-R`, `MuRIL`, `BanglaBERT`, `BanglishBERT`.

## Observation from Member B (own experience, NOT verified by Claude)
The `csebuetnlp` models (BanglaBERT family) handle Banglish better than the general multilingual models, but they cannot
handle English. Their cards do not mention romanized Bangla, so this is a hypothesis to test on the blind set.
Possible design if it holds: use the existing language detector to **route** each report - Bangla / Banglish text to
the csebuetnlp model, English text to the rules or an E5 model. Cost: these models need fine-tuning (more labelled
texts than the 63 we have) and their licence is non-commercial (cc-by-nc-sa-4.0).

## BanglishBERT details (verified 2026-12-04, asked by Member B)
- `csebuetnlp/banglishbert`: weights `pytorch_model.bin` 442,558,687 bytes (~0.44 GB); about 110 M parameters (ELECTRA discriminator).
- Card says it was pretrained "on large amounts of Bengali and English corpora" (so it is meant to be bilingual); romanized Bangla (Banglish) is **not mentioned**.
- Pretrained checkpoint for fine-tuning; licence cc-by-nc-sa-4.0 (non-commercial).
- The card says the authors' **normalization step is required** before tokenizing (separate normalizer package; install + offline availability in Docker not yet checked).
- CPU speed per report: not measured.

## Update (2026-12-04): what we learned since, and what is recommended
**Independent check of the keyword rules.** Member A's generated reports carry the true category of each text (written by her generator, not by Member B).
On those 601 texts the keyword rules were right 78.2% of the time (Bangla 78.8%, Banglish 66.7%, English 92.5%), against 94% on the author-written set.
Almost every mistake was a miss (a real complaint called "other"); seven phrasings explain all of them (slowly: আস্তে / aste; trouble: ঝামেলা / jhamela;
drain overflowing: ড্রেন / drain / উপচে; and a multi-word place name between "help" and "water"). Adding 12 words would lift this to 99.7%, but her
generator uses a small closed set of phrasings, so that only shows the gaps are filled; coverage of unseen real wording is what a blind set and a trained
model are for. Area mapping from the text alone was right on 601 of 601.

**Model choice (Member B's observation, not verified here):** BanglishBERT does not handle English texts well; XLM-R or MuRIL perform better.
Verified facts: MuRIL (Apache-2.0, ~0.95 GB) covers English and Bengali and was trained on transliterated text; XLM-R base (MIT, ~1.1 GB) covers English and
Bengali. Both are masked language models that need fine-tuning. BanglishBERT is non-commercial (cc-by-nc-sa-4.0).
Recommended plan: fine-tune MuRIL and XLM-R on the same labelled texts, compare them with the rules on the blind set per language (bn / banglish / en), keep one
(or none) and keep the rules as the fallback. Drop BanglishBERT unless it is used only for Bangla text.

## Result: fine-tuned MuRIL (google/muril-base-cased, Apache-2.0), measured 2026-12-04

Code: `scripts/make_training_texts.py` (360 training texts, 72 per label, 120 per language, written by Claude and labelled by Claude, NOT real citizen text),
`scripts/train_complaint_model.py` (CPU, 8 epochs, lr 5e-5, batch 16, max 64 tokens, seed 13), `scripts/eval_complaint_model.py`,
`app/roles/reports/model_classifier.py` (lazy torch import; used only if `models/muril_complaints/` exists AND `COMPLAINT_MODEL=muril`).
Extra packages are in `requirements-model.txt` (not in the Docker image or `requirements.txt`). **Weights (950 MB) are not in git** (GitHub's file limit is 100 MB;
`models/` is gitignored): rebuild with `python scripts/train_complaint_model.py` (about 15 minutes on this CPU; downloads the base model into `HF_HOME`).
Run 1 (5 epochs, lr 3e-5) under-trained (training loss 1.61 -> 1.51, i.e. still guessing); run 2's settings were chosen from the TRAINING loss, not from the test score.

Blind test (30 unseen texts, never used for training or for any choice), subtype label:

| Method | Right | Banglish | Bangla | English |
|---|---|---|---|---|
| Keyword rules | 17/30 = 57% | 6/10 | 3/10 | 8/10 |
| Fine-tuned MuRIL alone | **24/30 = 80%** | 6/10 | 8/10 | 10/10 |
| Hybrid (model if probability >= 0.5, else rules; fixed in advance) | 17/30 = 57% | 6/10 | 3/10 | 8/10 |

Dev set (63 texts the rules were written from, reference only): rules 61/63 = 97%, MuRIL 51/63 = 81%, hybrid 61/63 = 97%.

What this says, honestly:
- On unseen wording MuRIL alone beats the rules (80% vs 57%), mainly in Bangla script (8/10 vs 3/10) and English (10/10 vs 8/10). Banglish is no better (6/10).
- On the set the rules were written from, the rules win (97% vs 81%), as expected.
- The hybrid never uses the model: its probabilities are all 0.30-0.34 (five classes, so 0.2 is guessing), always below the fixed 0.5 threshold. The model is **under-confident, not
  wrong**: it needs more or better training data, not a lower threshold chosen by looking at the test set (that would tune on the test).
- Only 30 blind texts: one text is 3.3 points, and the uncertainty on 80% is roughly +/-15 points. Training and test texts were both written by Claude, so real
  citizen wording may be harder. Treat this as promising, not proven.
- The model is **wired into Role 3 as a second opinion and ON by default whenever `models/muril_complaints/` exists** (`classify_many` in `model_classifier.py`; `COMPLAINT_MODEL=off` switches it off). A fresh clone or the Docker image has no weights, so there it uses the keyword rules; mount or rebuild the weights to switch it on. With the pre-fixed 0.5 threshold it changes no label yet (0 of 30 blind texts reach p >= 0.5), so the ranking is identical with it on or off today (checked on scenario B: the model ran on all 10 texts, priority 0.1189 and confidence 0.60 unchanged). Any model error falls back to the keyword rules. Role 3's output shows which classifier ran (`details.classifier`).
Next steps that would change the picture: your teammate's real labelled texts for training and a larger blind set; more epochs or data until probabilities
separate; then fix a hybrid rule from the dev data and score it once on the blind set. XLM-R base has not been trained yet.
