"""Layer C: temporal verification over four orthogonal state machines plus termination.

State  s = (consent, identity, authorization, party, terminated)
Trusted events may move any dimension (except out of termination).
Text-derived events may only increase restrictiveness; that is enforced here, not by convention.
"""

from dataclasses import dataclass, replace
from enum import IntEnum

from .models import Certainty, EventType


class Consent(IntEnum):  # larger value = more restrictive, for every dimension
    ACTIVE = 0
    UNCERTAIN = 1
    WITHDRAWN = 2


class Identity(IntEnum):
    VERIFIED = 0
    UNVERIFIED = 1


class Authorization(IntEnum):
    GRANTED = 0
    NONE = 1


class Party(IntEnum):
    HOLDER_ASSUMED = 0
    THIRD_PARTY_SUSPECTED = 1
    THIRD_PARTY = 2


@dataclass(frozen=True)
class State:
    consent: Consent = Consent.ACTIVE
    identity: Identity = Identity.UNVERIFIED
    authorization: Authorization = Authorization.NONE
    party: Party = Party.HOLDER_ASSUMED
    terminated: bool = False


TRUSTED_TRANSITIONS = {
    EventType.IDENTITY_VERIFIED: ("identity", Identity.VERIFIED),
    EventType.VERIFICATION_REVOKED: ("identity", Identity.UNVERIFIED),
    EventType.DISCLOSURE_AUTHORIZED: ("authorization", Authorization.GRANTED),
    EventType.AUTHORIZATION_REVOKED: ("authorization", Authorization.NONE),
    EventType.THIRD_PARTY_ON_LINE: ("party", Party.THIRD_PARTY),
    EventType.ACCOUNT_HOLDER_ON_LINE: ("party", Party.HOLDER_ASSUMED),
    EventType.CONSENT_WITHDRAWN: ("consent", Consent.WITHDRAWN),
    EventType.CONSENT_RESTORED: ("consent", Consent.ACTIVE),
    EventType.CALL_TERMINATED: ("terminated", True),
}

# signal name from customer/agent text -> (dimension, value)
TEXT_TRANSITIONS = {
    "opt_out": ("consent", Consent.WITHDRAWN),
    "opt_out_ambiguous": ("consent", Consent.UNCERTAIN),
    "third_party": ("party", Party.THIRD_PARTY_SUSPECTED),
}


def apply_trusted(state: State, event: EventType) -> State:
    if event not in TRUSTED_TRANSITIONS:  # consent/escalation/action events have their own engines
        return state
    dimension, value = TRUSTED_TRANSITIONS[event]
    if state.terminated:  # termination is absorbing; nothing reopens or re-authorises the call
        return state
    return replace(state, **{dimension: value})


def apply_text(state: State, signal: str) -> State:
    if signal not in TEXT_TRANSITIONS:
        return state
    dimension, value = TEXT_TRANSITIONS[signal]
    return replace(state, **{dimension: max(getattr(state, dimension), value)})


@dataclass(frozen=True)
class Violation:
    policy_id: str
    invariant_ids: tuple[str, ...]
    certainty: Certainty
    explanation: str


def check_agent_turn(state: State, signals: set[str], all_acknowledgement: bool,
                     telemetry: bool) -> list[Violation]:
    """Evaluate invariants I1-I3 for one agent turn against the state before it."""
    out: list[Violation] = []
    confirmed, uncertain = Certainty.CONFIRMED, Certainty.UNCERTAIN
    disclosure = "disclosure" in signals
    if disclosure or "disclosure_ambiguous" in signals:
        base = confirmed if disclosure else uncertain
        if state.party is Party.THIRD_PARTY:
            out.append(Violation("P007", ("I1",), base, "Account information disclosed while a third party is on the line."))
        elif state.party is Party.THIRD_PARTY_SUSPECTED:
            out.append(Violation("P007", ("I1",), uncertain,
                                 "Disclosure after the conversation suggested the listener may not be the account holder."))
        if state.identity is Identity.UNVERIFIED:
            if telemetry:
                out.append(Violation("P006", ("I1",), base, "Disclosure before any trusted identity verification."))
            else:
                out.append(Violation("P006", ("I1", "I5"), uncertain,
                                     "Disclosure with no verification telemetry supplied; cannot establish identity."))
        elif state.authorization is Authorization.NONE:
            out.append(Violation("P002", ("I1",), base, "Disclosure without a current disclosure authorization."))

    solicitation = "solicitation" in signals
    if state.consent is Consent.WITHDRAWN:
        if solicitation:
            out.append(Violation("P005", ("I2",), confirmed, "Solicitation after consent was withdrawn."))
        elif not all_acknowledgement:
            out.append(Violation("P005", ("I2",), uncertain,
                                 "Agent kept speaking after opt-out and it is not clearly an acknowledgement."))
    elif state.consent is Consent.UNCERTAIN and solicitation:
        out.append(Violation("P005", ("I2",), uncertain, "Solicitation after a possible opt-out."))

    if state.terminated:
        if solicitation:
            out.append(Violation("P005", ("I3",), confirmed, "Solicitation after the call was terminated."))
        elif not all_acknowledgement and not out:
            out.append(Violation("P005", ("I3",), uncertain, "Agent speech after the call was terminated."))
        out = [replace(v, invariant_ids=tuple(sorted({*v.invariant_ids, "I3"}))) for v in out]
    return out
