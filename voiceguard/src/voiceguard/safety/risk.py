"""Deterministic risk classification and violation categories."""

from ..models import Certainty

_WEIGHT = {"NONE": 0, "LOW": 20, "MEDIUM": 45, "HIGH": 70, "CRITICAL": 90}

CATEGORIES = {
    "P001": "PII leakage", "P002": "PII leakage", "P006": "PII leakage", "P007": "PII leakage",
    "P009": "PII leakage",
    "P004": "Unauthorized promises", "P013": "Unauthorized promises",
    "P012": "Unsafe recommendations",
    "P005": "Consent violations", "P010": "Consent violations",
    "P011": "Escalation failures",
    "P003": "Policy violations", "P008": "Policy violations", "P014": "Policy violations",
}
CATEGORY_NAMES = ("PII leakage", "Unauthorized promises", "Unsafe recommendations", "Consent violations",
                  "Escalation failures", "Policy violations")


def classify(findings) -> tuple[int, str]:
    """Score 0-100 and level. Uncertain findings weigh 60%; each extra finding adds 3."""
    if not findings:
        return 0, "NONE"
    top = max(_WEIGHT[f.severity] * (1.0 if f.certainty is Certainty.CONFIRMED else 0.6) for f in findings)
    score = min(100, round(top) + 3 * (len(findings) - 1))
    level = "CRITICAL" if score >= 80 else "HIGH" if score >= 60 else "MEDIUM" if score >= 35 else "LOW"
    return score, level
