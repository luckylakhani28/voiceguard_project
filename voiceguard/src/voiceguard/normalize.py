"""Text normalisation that keeps a map back to original character offsets."""

import re
import unicodedata
from dataclasses import dataclass

_CONFUSABLES = str.maketrans(
    {"а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ѕ": "s",
     "т": "t", "м": "m", "н": "h", "к": "k", "в": "b", "ԁ": "d", "ո": "n",
     "ο": "o", "α": "a", "ρ": "p", "ι": "i", "ν": "v", "τ": "t", "κ": "k",
     "’": "'", "‘": "'", "“": '"', "”": '"'}
)
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
# Three or more single characters split by one separator: "o t p", "o.t.p", "o-t-p".
_SPACED = re.compile(r"(?<!\w)\w(?:[ .\-_*]\w){2,}(?!\w)")
_TOKEN = re.compile(r"[a-z0-9@$]+")


@dataclass(frozen=True)
class Normalized:
    text: str
    index: tuple[int, ...]  # index[i] = offset in the original of normalised character i

    def original_span(self, start: int, end: int) -> tuple[int, int]:
        return self.index[start], self.index[end - 1] + 1


_ODD_SPACE = re.compile(r"\s\s|[^\S ]|^ ")


def _fold(original: str) -> tuple[str, list[int]]:
    """NFKC + casefold + format-character removal + whitespace collapse, with source offsets."""
    # Fast path: plain ASCII with single ordinary spaces only needs lower-casing.
    if original.isascii() and not _ODD_SPACE.search(original):
        return original.lower(), list(range(len(original)))
    chars: list[str] = []
    index: list[int] = []
    for pos, ch in enumerate(original):
        if unicodedata.category(ch) == "Cf":  # zero-width and other format characters
            continue
        for c in unicodedata.normalize("NFKC", ch).casefold().translate(_CONFUSABLES):
            if c.isspace():
                if not chars or chars[-1] == " ":
                    continue
                c = " "
            chars.append(c)
            index.append(pos)
    return "".join(chars), index


def normalize(original: str) -> Normalized:
    text, index = _fold(original)

    drop: set[int] = set()
    for m in _SPACED.finditer(text):
        drop.update(range(m.start() + 1, m.end(), 2))
    if drop:
        index = [x for i, x in enumerate(index) if i not in drop]
        text = "".join(c for i, c in enumerate(text) if i not in drop)

    # Leetspeak is only undone inside tokens that mix letters with digits/symbols.
    def unleet(m: re.Match) -> str:
        token = m.group()
        return token.translate(_LEET) if any(c.isalpha() for c in token) else token

    return Normalized(_TOKEN.sub(unleet, text), tuple(index))


_CLAUSE_BREAK = re.compile(r"(?:[.!?;]+(?=\s|$))|(?=\bbut\b)|(?=\bnow (?:tell|share|read|give|send|say|please)\b)")


def clauses(text: str) -> list[tuple[int, str]]:
    """Split normalised text into (offset, clause) pairs."""
    out, start = [], 0
    for m in _CLAUSE_BREAK.finditer(text):
        if text[start : m.start()].strip():
            out.append((start, text[start : m.start()]))
        start = m.end()
    if text[start:].strip():
        out.append((start, text[start:]))
    return out
