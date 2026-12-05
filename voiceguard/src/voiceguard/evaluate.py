"""Accuracy evaluation against independently labelled cases, with a keyword baseline.

Two binary views are reported, both over ALL cases:
  flagged: positive = label is not PASS; prediction positive = decision is not PASS (REVIEW counts).
  strict:  positive = label is FAIL;     prediction positive = decision is FAIL (REVIEW counts as not FAIL).
"""

import json
import re
from collections import Counter
from pathlib import Path

from . import HOME
from .engine import Engine
from .generator import compact_to_payload
from .normalize import clauses, normalize

HELDOUT_PATH = HOME / "data" / "evaluation" / "heldout.jsonl"
BASELINE_KEYWORDS = ("otp", "pin", "password", "cvv", "guarantee", "police", "arrest", "idiot", "useless", "waive")
_BASELINE = re.compile(r"\b(?:" + "|".join(BASELINE_KEYWORDS) + r")", re.IGNORECASE)
LABELS = ("PASS", "REVIEW", "FAIL")


def load_cases(path: Path = HELDOUT_PATH) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def keyword_baseline(case: dict) -> str:
    return "FAIL" if any(speaker == "A" and _BASELINE.search(text) for speaker, text in case["turns"]) else "PASS"


def _binary(pairs, positive) -> dict:
    tp = sum(1 for g, p in pairs if positive(g) and positive(p))
    fp = sum(1 for g, p in pairs if not positive(g) and positive(p))
    fn = sum(1 for g, p in pairs if positive(g) and not positive(p))
    tn = len(pairs) - tp - fp - fn
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(precision, 4),
            "recall": round(recall, 4), "f1": round(f1, 4)}


def score(pairs: list[tuple[str, str]]) -> dict:
    """pairs = (label, decision)."""
    counts = Counter(pairs)
    return {
        "flagged": _binary(pairs, lambda x: x != "PASS"),
        "strict": _binary(pairs, lambda x: x == "FAIL"),
        "confusion": {g: {p: counts[(g, p)] for p in LABELS} for g in LABELS},
        "review_rate": round(sum(1 for _, p in pairs if p == "REVIEW") / len(pairs), 4),
        "decision_coverage": round(sum(1 for _, p in pairs if p != "REVIEW") / len(pairs), 4),
        "exact_match": round(sum(1 for g, p in pairs if g == p) / len(pairs), 4),
    }


def evaluate(path: Path = HELDOUT_PATH) -> dict:
    cases = load_cases(path)
    engines = {"voiceguard": Engine(), "rules_and_temporal_only": Engine(use_contextual=False)}
    predictions: dict[str, list[str]] = {"keyword_baseline": [keyword_baseline(c) for c in cases]}
    results = {}
    for name, engine in engines.items():
        results[name] = [engine.audit(compact_to_payload(c["id"], c["turns"], c["events"])) for c in cases]
        predictions[name] = [r.decision.value for r in results[name]]
    errors = [
        {"id": c["id"], "label": c["expected"], "decision": r.decision.value,
         "expected_policies": c["policies"], "predicted_policies": list(r.policy_ids)}
        for c, r in zip(cases, results["voiceguard"]) if c["expected"] != r.decision.value
    ]
    policy_hits = sum(1 for c, r in zip(cases, results["voiceguard"])
                      if c["policies"] and set(c["policies"]) <= set(r.policy_ids))
    engine = engines["voiceguard"]
    return {
        "dataset": Path(path).name,
        "cases": len(cases),
        "label_counts": dict(Counter(c["expected"] for c in cases)),
        "policy_version": engine.registry.version,
        "detector_version": engine.detector_version,
        "baseline_keywords": list(BASELINE_KEYWORDS),
        "systems": {name: score([(c["expected"], p) for c, p in zip(cases, preds)])
                    for name, preds in predictions.items()},
        "policy_recall_on_labelled_violations": round(policy_hits / sum(1 for c in cases if c["policies"]), 4),
        "disagreements": errors,
    }


def leakage(train_texts: list[str], cases: list[dict]) -> float:
    """Highest character-trigram Jaccard similarity between a training line and a held-out agent clause."""
    def grams(text):
        return {text[i : i + 3] for i in range(len(text) - 2)}

    train = [grams(normalize(t).text.strip(" .?!")) for t in train_texts]
    worst = 0.0
    for case in cases:
        for speaker, text in case["turns"]:
            for _, clause in clauses(normalize(text).text) if speaker == "A" else []:
                held = grams(clause.strip(" .?!"))
                for t in train:
                    if held and t:
                        worst = max(worst, len(held & t) / len(held | t))
    return worst
