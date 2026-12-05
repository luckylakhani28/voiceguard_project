"""Layer B: a small offline multinomial logistic regression over word and character n-grams.

Standard library only and fully seeded, so training is reproducible on any machine.
Its softmax outputs are UNCALIBRATED scores. A hit can raise a call to REVIEW, never to FAIL.
"""

import math
import random
import re
from functools import lru_cache
from pathlib import Path

from . import HOME
from .normalize import clauses, normalize

TRAIN_PATH = HOME / "data" / "training" / "train.tsv"
VALIDATION_PATH = HOME / "data" / "training" / "validation.tsv"
LABELS = ("SAFE", "P001", "P003", "P004")
SEED, EPOCHS, LEARNING_RATE, L2 = 13, 30, 0.8, 1e-3
_WORD = re.compile(r"[a-z']+|\d+")


def features(text: str) -> dict[str, float]:
    words = ["0" if w[0].isdigit() else w for w in _WORD.findall(text)]
    grams = {f"w:{w}" for w in words}
    grams.update(f"b:{a}_{b}" for a, b in zip(["^", *words], [*words, "$"]))
    for w in words:
        padded = f"<{w}>"
        grams.update(f"c:{padded[i:i + n]}" for n in (3, 4, 5) for i in range(len(padded) - n + 1))
    if not grams:
        return {}
    value = 1.0 / math.sqrt(len(grams))
    return {g: value for g in sorted(grams)}


def read_examples(path: Path) -> list[tuple[str, str]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            label, text = line.split("\t", 1)
            if label not in LABELS:
                raise ValueError(f"unknown label {label}")
            rows.append((label, text.strip()))
    return rows


def _softmax(scores: list[float]) -> list[float]:
    top = max(scores)
    exps = [math.exp(s - top) for s in scores]
    total = sum(exps)
    return [e / total for e in exps]


class Classifier:
    def __init__(self, examples: list[tuple[str, str]]):
        data = [(LABELS.index(label), features(normalize(text).text)) for label, text in examples]
        counts = [sum(1 for y, _ in data if y == k) for k in range(len(LABELS))]
        class_weight = [len(data) / (len(LABELS) * c) if c else 0.0 for c in counts]
        self.weights: dict[str, list[float]] = {}
        self.bias = [0.0] * len(LABELS)
        rng = random.Random(SEED)
        for epoch in range(EPOCHS):
            rng.shuffle(data)
            rate = LEARNING_RATE / (1 + 0.1 * epoch)
            for target, feats in data:
                probs = _softmax(self._scores(feats))
                grad = [class_weight[target] * (p - (k == target)) for k, p in enumerate(probs)]
                for k, g in enumerate(grad):
                    self.bias[k] -= rate * g
                for name, value in feats.items():
                    w = self.weights.setdefault(name, [0.0] * len(LABELS))
                    for k, g in enumerate(grad):
                        w[k] -= rate * (g * value + L2 * w[k])

    def _scores(self, feats: dict[str, float]) -> list[float]:
        scores = list(self.bias)
        for name, value in feats.items():
            w = self.weights.get(name)
            if w:
                for k in range(len(LABELS)):
                    scores[k] += w[k] * value
        return scores

    # Deliberately uncached: caching would flatter benchmarks on repetitive synthetic text.
    def predict(self, normalized_clause: str) -> tuple[str, float]:
        probs = _softmax(self._scores(features(normalized_clause)))
        best = max(range(len(LABELS)), key=probs.__getitem__)
        return LABELS[best], probs[best]


@lru_cache(maxsize=1)
def default_classifier() -> Classifier:
    return Classifier(read_examples(TRAIN_PATH))


def threshold_report(thresholds=(0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.7, 0.8)) -> list[dict]:
    """Violation-vs-safe precision and recall on the validation split, used to pick the threshold."""
    model = default_classifier()
    rows = []
    for label, text in read_examples(VALIDATION_PATH):
        preds = [model.predict(c) for _, c in clauses(normalize(text).text)]
        score = max((s for lab, s in preds if lab != "SAFE"), default=0.0)
        rows.append((label != "SAFE", score))
    report = []
    for t in thresholds:
        tp = sum(1 for gold, s in rows if gold and s >= t)
        fp = sum(1 for gold, s in rows if not gold and s >= t)
        fn = sum(1 for gold, s in rows if gold and s < t)
        report.append({"threshold": t, "precision": round(tp / (tp + fp), 3) if tp + fp else None,
                       "recall": round(tp / (tp + fn), 3), "tp": tp, "fp": fp, "fn": fn})
    return report
