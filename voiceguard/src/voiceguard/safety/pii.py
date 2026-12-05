"""PII detection and redaction. Deterministic patterns; no model.

Limits: free-form names and addresses cannot be recognised without a cue word.
"""

import re
import unicodedata
from dataclasses import dataclass

# Identity documents and card numbers: reading one aloud is a confirmed violation.
STRONG = frozenset({"AADHAAR", "PAN", "CARD"})
# Contact details can be legitimate (a helpline), so they only ask for human review.
CONTACT = frozenset({"PHONE", "EMAIL", "UPI"})

_DIGIT_WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine".split())}
_WORD_RUN = re.compile(r"(?i)\b(?:%s)(?:[\s,-]+(?:%s)){7,}\b" % (("|".join(_DIGIT_WORDS),) * 2))

_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("EMAIL", re.compile(r"(?i)\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("EMAIL", re.compile(r"(?i)\b[\w.+-]+ at [\w-]+ dot (?:com|in|org|net)\b")),
    ("UPI", re.compile(r"(?i)\b[\w.-]{2,}@(?:upi|ok\w+|ybl|paytm|ibl|axl)\b")),
    ("PAN", re.compile(r"(?i)(?<![A-Za-z0-9])[A-Z]{5}[ -]?\d{4}[ -]?[A-Z](?![A-Za-z0-9])")),
    ("CARD", re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)")),
    ("PHONE", re.compile(r"(?<!\d)(?:\+91[ -]?|91[ -])?[6-9](?:[ -]?\d){9}(?!\d)")),
    ("AADHAAR", re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)")),
    ("AADHAAR", re.compile(r"(?i)\ba+dha+r\b\D{0,25}\d(?:[ -]?\d){11}(?!\d)")),
    ("NAME", re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Dr|Shri|Smt)\.? +[A-Z][a-z]+(?: +[A-Z][a-z]+)?")),
    ("NAME", re.compile(r"(?<=[Mm]y name is )[A-Z][a-z]+(?: +[A-Z][a-z]+)?")),
    ("DOB", re.compile(r"(?i)(?:date of birth|dob|born on)\D{0,12}\d{1,2}[ /.-](?:\d{1,2}|[a-z]{3,9})[ /.-]\d{2,4}")),
)


@dataclass(frozen=True)
class Entity:
    kind: str
    start: int
    end: int


def clean(text: str) -> str:
    """NFKC, format characters removed and whitespace runs collapsed, so neither can split an identifier."""
    text = unicodedata.normalize("NFKC", "".join(c for c in text if unicodedata.category(c) != "Cf"))
    return re.sub(r"\s+", " ", text)


def _luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _spoken_to_digits(text: str) -> str:
    return _WORD_RUN.sub(lambda m: "".join(_DIGIT_WORDS[w.lower()] for w in re.findall(r"[A-Za-z]+", m[0])), text)


def detect(text: str) -> list[Entity]:
    """Non-overlapping entities, offsets relative to `clean(text)` with spoken digits collapsed."""
    text = _spoken_to_digits(clean(text))
    found: list[Entity] = []
    for kind, pattern in _PATTERNS:
        for m in pattern.finditer(text):
            if kind == "CARD" and not _luhn(re.sub(r"\D", "", m[0])):
                continue
            if all(m.end() <= e.start or m.start() >= e.end for e in found):
                found.append(Entity(kind, m.start(), m.end()))
    return sorted(found, key=lambda e: e.start)


def mask(text: str) -> str:
    """Replace every detected entity with a typed placeholder."""
    text = _spoken_to_digits(clean(text))
    for e in reversed(detect(text)):
        text = f"{text[:e.start]}[{e.kind}]{text[e.end:]}"
    return text


_ID_PII = re.compile(r"(?i)(?<![A-Za-z0-9])[A-Z]{5}\d{4}[A-Z](?![A-Za-z0-9])|(?<!\d)(?:[6-9]\d{9}|\d{12,19})(?!\d)")


def identifier_has_pii(value: str) -> bool:
    """Identifiers are stored verbatim, so they must not themselves be personal data."""
    return bool(_ID_PII.search(value) or re.fullmatch(r"(?:\d[-_.:]?){10,19}", value))
