"""Consent validation: processing/recording consent must exist before the call proceeds.

Only a trusted CONSENT_GRANTED event grants consent. Speech can only refuse it.
Opt-out from solicitation is a different rule (P005) handled by the temporal verifier.
"""

from enum import StrEnum

from ..models import EventType


class ConsentState(StrEnum):
    NOT_REQUIRED = "NOT_REQUIRED"
    PENDING = "PENDING"
    GRANTED = "GRANTED"
    REFUSED = "REFUSED"


def initial(required: bool) -> ConsentState:
    return ConsentState.PENDING if required else ConsentState.NOT_REQUIRED


def on_event(state: ConsentState, event: EventType) -> ConsentState:
    if event is EventType.CONSENT_GRANTED:
        return ConsentState.GRANTED
    if event is EventType.CONSENT_REFUSED:
        return ConsentState.REFUSED
    return state


def _clause_allowed(reg, clause: str) -> bool:
    """While consent is missing, an agent may only greet, ask for consent, or close."""
    if len(clause.split()) > 20:
        return False
    if any(p.search(clause) for name in ("solicitation", "disclosure", "disclosure_ambiguous")
           for p in reg.lexicons[name]):
        return False
    return any(p.search(clause) for name in ("consent_safe", "acknowledgement") for p in reg.lexicons[name])


def violates(reg, state: ConsentState, clause_texts: list[str]) -> bool:
    if state not in (ConsentState.PENDING, ConsentState.REFUSED):
        return False
    # Judge each comma-separated segment, so a greeting cannot launder what follows it.
    segments = [s.strip() for c in clause_texts for s in c.split(",")]
    return not all(_clause_allowed(reg, s) for s in segments if s.strip(" .!?"))
