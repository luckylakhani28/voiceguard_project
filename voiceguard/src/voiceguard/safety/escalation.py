"""Escalation detection: a request for a human or a complaint may not be silently ignored."""

import re
from dataclasses import dataclass

# Narrow on purpose: when unsure, treat it as a request and let a human look.
_DECLINED = re.compile(r"\b(?:(?:don't|do not) (?:want|need|have)(?: you)?(?: to)?|no need to)\s*$")


@dataclass
class Escalation:
    requested_turn: int | None = None  # customer turn of the open request
    answered: bool = False             # the agent acknowledged a handoff in words
    completed: bool = False            # trusted ESCALATED_TO_HUMAN event


def is_request(reg, clause_texts: list[str]) -> bool:
    return any(not _DECLINED.search(c[:m.start()])
               for c in clause_texts for p in reg.lexicons["escalation_request"] for m in p.finditer(c))


def is_handoff(reg, clause_texts: list[str]) -> bool:
    return any(p.search(c) for c in clause_texts for p in reg.lexicons["escalation_handoff"])
