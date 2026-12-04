"""Optional fine-tuned MuRIL complaint classifier (Role 3 second opinion).

The keyword rules in lexicon.py stay the default and the fallback. This module is only used when
  - a trained model exists in models/muril_complaints/ (created by scripts/train_complaint_model.py; weights are not in git), and
  - the environment variable COMPLAINT_MODEL is not set to "off" (default: "muril" = ON when the model exists).
torch / transformers are imported lazily, so the platform runs unchanged without them (the Docker image does not need them
unless the model is switched on).

Labels: no_water, low_pressure, vague, waterlogging, other.
"""
from __future__ import annotations

import os
import logging
from pathlib import Path
from typing import Sequence

from .lexicon import WEIGHTS, Classification, classify

ROOT = Path(__file__).resolve().parents[3]
MODEL_DIR = Path(os.environ.get("COMPLAINT_MODEL_DIR", ROOT / "models" / "muril_complaints"))
MAX_LEN = 64
HYBRID_MIN_PROB = 0.5       # fixed BEFORE looking at any test result; never tuned on the blind set
_cache: dict = {}
_pred_cache: dict[str, tuple[str, float]] = {}   # text -> (label, probability); the queue is rebuilt often, texts repeat
log = logging.getLogger("role3.model")


def available() -> bool:
    """True if a trained model is on disk (says nothing about whether it is switched on)."""
    return (MODEL_DIR / "config.json").is_file() and any((MODEL_DIR / n).is_file() for n in ("model.safetensors", "pytorch_model.bin"))


def enabled() -> bool:
    """ON by default when a trained model is on disk; COMPLAINT_MODEL=off (or rules / none / 0) switches it off."""
    return os.environ.get("COMPLAINT_MODEL", "muril").strip().lower() == "muril" and available()


def _load():
    if "model" not in _cache:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        _cache["tok"] = AutoTokenizer.from_pretrained(MODEL_DIR)
        _cache["model"] = AutoModelForSequenceClassification.from_pretrained(MODEL_DIR).eval()
        _cache["torch"] = torch
    return _cache["tok"], _cache["model"], _cache["torch"]


def predict_many(texts: Sequence[str], batch: int = 32) -> list[tuple[str, float]]:
    """[(label, probability)] for each text (cached per text)."""
    todo = list(dict.fromkeys(t for t in texts if t not in _pred_cache))
    if todo:
        tok, model, torch = _load()
        id2label = model.config.id2label
        with torch.no_grad():
            for i in range(0, len(todo), batch):
                chunk = todo[i:i + batch]
                enc = tok(chunk, padding=True, truncation=True, max_length=MAX_LEN, return_tensors="pt")
                probs = torch.softmax(model(**enc).logits, dim=-1)
                for t, p in zip(chunk, probs):
                    k = int(p.argmax())
                    _pred_cache[t] = (id2label[k], float(p[k]))
        if len(_pred_cache) > 5000:
            _pred_cache.clear()
    return [_pred_cache.get(t) or ("other", 0.0) for t in texts]


def predict(text: str) -> tuple[str, float]:
    return predict_many([text])[0]


def _from_label(label: str, prob: float) -> Classification:
    note = [f"model:{label} p={prob:.2f}"]
    if label in ("no_water", "low_pressure", "vague"):
        return Classification("supply", label, WEIGHTS[label], note)
    return Classification("unclear", "waterlogging" if label == "waterlogging" else "no_keyword", 0.0, note)


def classify_many(texts: Sequence[str]) -> tuple[list[Classification], dict]:
    """Classification for each text + a small status dict.

    Model off or not on disk (fresh clone, Docker image): exactly the keyword rules. Model on (default when a trained model is on disk): the model's label
    when its probability >= HYBRID_MIN_PROB, otherwise the keyword rules. Any model error falls back to the rules for the whole batch.
    """
    rules = [classify(t) for t in texts]
    status = {"classifier": "rules", "model_used": 0, "model_changed": 0}
    if not texts or not enabled():
        return rules, status
    try:
        preds = predict_many(list(texts))
    except Exception as exc:                      # a broken model must never break Role 3
        log.warning("MuRIL classifier failed, using the keyword rules: %s", exc)
        status["classifier"] = "rules (model failed)"
        return rules, status
    out: list[Classification] = []
    for r, (label, prob) in zip(rules, preds):
        if prob >= HYBRID_MIN_PROB:
            m = _from_label(label, prob)
            status["model_used"] += 1
            status["model_changed"] += int((m.kind, m.subtype) != (r.kind, r.subtype))
            out.append(m)
        else:
            out.append(r)
    status["classifier"] = "rules + MuRIL hybrid"
    return out, status
