"""Fine-tune google/muril-base-cased to classify citizen complaints (Role 3 second opinion). CPU only.

Run:  python scripts/train_complaint_model.py            (downloads the base model into HF_HOME on first use)

Training data : data/eval/complaint_train.csv   (Claude-written, labelled; see scripts/make_training_texts.py)
Test data     : data/eval/teammate_blind.csv    (NEVER used here; scored by scripts/eval_complaint_model.py)
Output        : models/muril_complaints/        (weights are NOT committed to git: models/ is gitignored)

Run 1 (5 epochs, lr 3e-5) was undertrained: training loss only fell 1.61 -> 1.51 (1.61 = guessing), probabilities stayed flat
(~0.22). Run 2 uses lr 5e-5 and 8 epochs, chosen from the TRAINING loss only, not from the test score. Both runs are reported.
Licence: google/muril-base-cased is Apache-2.0.
"""
from __future__ import annotations

import csv
import json
import random
import sys
import time
from pathlib import Path

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

ROOT = Path(__file__).resolve().parents[1]
BASE = "google/muril-base-cased"
LABELS = ["no_water", "low_pressure", "vague", "waterlogging", "other"]
TRAIN_CSV = ROOT / "data" / "eval" / "complaint_train.csv"
OUT_DIR = ROOT / "models" / "muril_complaints"
EPOCHS, LR, BATCH, MAX_LEN, SEED = 8, 5e-5, 16, 64, 13


def load_rows(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    random.seed(SEED)
    torch.manual_seed(SEED)
    torch.set_num_threads(max(1, torch.get_num_threads()))
    rows = load_rows(TRAIN_CSV)
    assert all(r["label"] in LABELS for r in rows)
    tok = AutoTokenizer.from_pretrained(BASE)
    model = AutoModelForSequenceClassification.from_pretrained(
        BASE, num_labels=len(LABELS), id2label=dict(enumerate(LABELS)), label2id={l: i for i, l in enumerate(LABELS)})
    opt = torch.optim.AdamW(model.parameters(), lr=LR, weight_decay=0.01)
    steps = EPOCHS * ((len(rows) + BATCH - 1) // BATCH)
    sched = get_linear_schedule_with_warmup(opt, int(0.1 * steps), steps)
    print(f"{len(rows)} training texts, {steps} steps, labels {LABELS}", flush=True)
    t0 = time.time()
    for epoch in range(1, EPOCHS + 1):
        random.shuffle(rows)
        model.train()
        total, correct, loss_sum = 0, 0, 0.0
        for i in range(0, len(rows), BATCH):
            batch = rows[i:i + BATCH]
            enc = tok([r["text"] for r in batch], padding=True, truncation=True, max_length=MAX_LEN, return_tensors="pt")
            y = torch.tensor([LABELS.index(r["label"]) for r in batch])
            out = model(**enc, labels=y)
            out.loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step(); sched.step(); opt.zero_grad()
            loss_sum += out.loss.item() * len(batch)
            correct += int((out.logits.argmax(-1) == y).sum()); total += len(batch)
        print(f"epoch {epoch}/{EPOCHS}  loss {loss_sum / total:.3f}  train accuracy {correct / total:.1%}  "
              f"({time.time() - t0:.0f}s)", flush=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(OUT_DIR)
    tok.save_pretrained(OUT_DIR)
    (OUT_DIR / "training_info.json").write_text(json.dumps(
        {"base": BASE, "labels": LABELS, "epochs": EPOCHS, "lr": LR, "batch": BATCH, "max_len": MAX_LEN, "seed": SEED,
         "train_texts": len(rows), "train_file": TRAIN_CSV.name, "note": "trained on Claude-written texts; test = teammate_blind.csv"},
        indent=2), encoding="utf-8")
    print(f"saved to {OUT_DIR.relative_to(ROOT)}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
