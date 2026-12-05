"""Evidence redaction. Applied before any text can leave the audit engine."""

import re

from .normalize import normalize
from .safety import pii

MASK = "[REDACTED]"
_NUMBER_WORD = r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|lakh|crore|million|double|triple)"
_RULES = (
    re.compile(r"(?i)\b[\w.+-]+@[\w-]+\.[\w.-]+"),
    # The value following a credential keyword, even if alphabetic.
    # Group 1 is the keyword and connector, which is kept. (A look-behind cannot be variable width.)
    re.compile(r"(?i)(\b(?:otp|pin|cvv|cvc|password|passcode|mpin|code)\b\s*(?:is|:|=|-)\s*)\S+"),
    re.compile(rf"(?i)\b{_NUMBER_WORD}(?:[\s,.-]+{_NUMBER_WORD})*\b"),
    re.compile(r"\d+(?:[\s,./-]+\d+)*"),  # every digit run, any Unicode script
)


def redact(text: str, limit: int = 160) -> str:
    text = pii.mask(text)  # typed placeholders first, so no identifier fragment survives
    # Credential values have no reliable word boundary. Drop the entire suffix,
    # using the detector's normalisation and offset map for obfuscated keywords.
    norm = normalize(text)
    credential = re.search(r"\b(?:otp|pin|cvv|cvc|password|passcode|mpin|code|one[- ]time password)\b", norm.text)
    if credential:
        end = norm.original_span(credential.start(), credential.end())[1]
        text = text[:end] + ' ' + MASK
    for rule in _RULES:
        text = rule.sub(lambda m: (m.group(1) if m.re.groups else "") + MASK, text)
    text = "".join("#" if c.isnumeric() else c for c in text)  # numerics NFKC leaves behind
    return text if len(text) <= limit else text[: limit - 1] + "…"
