"""Optional fine-tuned MuRIL complaint classifier (Role 3 second opinion).

The keyword rules in lexicon.py stay the default and the fallback. This module is only used when
  - a trained model exists in models/muril_complaints/ (created by scripts/train_complaint_model.py; weights are not in git), and
  - the environment variable COMPLAINT_MODEL is "muril".
torch / transformers are imported lazily, so the platform runs unchanged without them (the Docker image does not need them
unless the model is switched on).

Labels: no_water, low_pressure, vague, waterlogging, other.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[3]
MODEL_DIR = Path(os.environ.get("COMPLAINT_MODEL_DIR", ROOT / "models" / "muril_complaints"))
MAX_LEN = 64
_cache: dict = {}


def available() -> bool:
    """True if a trained model is on disk (says nothing about whether it is switched on)."""
    return (MODEL_DIR / "config.json").is_file() and any((MODEL_DIR / n).is_file() for n in ("model.safetensors", "pytorch_model.bin"))


def enabled() -> bool:
    return os.environ.get("COMPLAINT_MODEL", "").lower() == "muril" and available()


def _load():
    if "model" not in _cache:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        _cache["tok"] = AutoTokenizer.from_pretrained(MODEL_DIR)
        _cache["model"] = AutoModelForSequenceClassification.from_pretrained(MODEL_DIR).eval()
        _cache["torch"] = torch
    return _cache["tok"], _cache["model"], _cache["torch"]


def predict_many(texts: Sequence[str], batch: int = 32) -> list[tuple[str, float]]:
    """[(label, probability)] for each text."""
    tok, model, torch = _load()
    id2label = model.config.id2label
    out: list[tuple[str, float]] = []
    with torch.no_grad():
        for i in range(0, len(texts), batch):
            enc = tok(list(texts[i:i + batch]), padding=True, truncation=True, max_length=MAX_LEN, return_tensors="pt")
            probs = torch.softmax(model(**enc).logits, dim=-1)
            for p in probs:
                k = int(p.argmax())
                out.append((id2label[k], float(p[k])))
    return out


def predict(text: str) -> tuple[str, float]:
    return predict_many([text])[0]
