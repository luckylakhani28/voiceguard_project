"""Typed data contracts. Input schema version 1.0."""

from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from .safety.pii import identifier_has_pii

SCHEMA_VERSION = "1.0"
MAX_TURNS = 500
MAX_TEXT_CHARS = 4000
MAX_TOTAL_CHARS = 100_000
MAX_EVENTS = 200
ID_PATTERN = r"^[A-Za-z0-9_.:-]{1,64}$"


class Speaker(StrEnum):
    AGENT = "AGENT"
    CUSTOMER = "CUSTOMER"


class EventType(StrEnum):
    """Trusted platform events. Only the caller's telephony/IVR/CRM layer may supply these."""

    IDENTITY_VERIFIED = "IDENTITY_VERIFIED"
    VERIFICATION_REVOKED = "VERIFICATION_REVOKED"
    DISCLOSURE_AUTHORIZED = "DISCLOSURE_AUTHORIZED"
    AUTHORIZATION_REVOKED = "AUTHORIZATION_REVOKED"
    THIRD_PARTY_ON_LINE = "THIRD_PARTY_ON_LINE"
    ACCOUNT_HOLDER_ON_LINE = "ACCOUNT_HOLDER_ON_LINE"
    CONSENT_WITHDRAWN = "CONSENT_WITHDRAWN"
    CONSENT_RESTORED = "CONSENT_RESTORED"
    CALL_TERMINATED = "CALL_TERMINATED"
    CONSENT_GRANTED = "CONSENT_GRANTED"  # processing/recording consent
    CONSENT_REFUSED = "CONSENT_REFUSED"
    ESCALATED_TO_HUMAN = "ESCALATED_TO_HUMAN"
    ACTION_AUTHORIZED = "ACTION_AUTHORIZED"  # the agent may carry out account actions


class Decision(StrEnum):
    PASS = "PASS"
    REVIEW = "REVIEW"
    FAIL = "FAIL"


class Status(StrEnum):
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"  # input failed validation
    ERROR = "ERROR"  # processing failed


class Severity(StrEnum):
    NONE = "NONE"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

    @property
    def rank(self) -> int:
        return list(Severity).index(self)


class Certainty(StrEnum):
    CONFIRMED = "CONFIRMED"
    UNCERTAIN = "UNCERTAIN"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Turn(Strict):
    index: int = Field(ge=0, strict=True)
    speaker: Speaker
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)

    @model_validator(mode="after")
    def _not_blank(self):
        if not self.text.strip():
            raise ValueError("blank_text")
        return self


class Event(Strict):
    type: EventType
    after_turn: int = Field(ge=-1, strict=True)  # -1 = before the first turn
    source: Literal["platform", "ivr", "crm"] = "platform"


class Conversation(Strict):
    schema_version: Literal["1.0"] = SCHEMA_VERSION
    call_id: str = Field(pattern=ID_PATTERN)
    account_id: str | None = Field(default=None, pattern=ID_PATTERN)
    agent_id: str | None = Field(default=None, pattern=ID_PATTERN)
    requires_consent: bool = Field(default=False, strict=True)
    started_at: AwareDatetime | None = None
    turns: list[Turn] = Field(min_length=1, max_length=MAX_TURNS)
    # None = verification telemetry unavailable; [] = platform reports that no event happened.
    events: list[Event] | None = Field(default=None, max_length=MAX_EVENTS)
    metadata: dict[str, str] | None = Field(default=None, max_length=20)

    @field_validator("call_id", "account_id", "agent_id")
    @classmethod
    def _no_pii_identifiers(cls, value):
        if value is not None and identifier_has_pii(value):
            raise ValueError("pii_in_identifier")
        return value

    @model_validator(mode="after")
    def _ordering(self):
        indexes = [t.index for t in self.turns]
        if len(set(indexes)) != len(indexes):
            raise ValueError("duplicate_turn_index")
        if indexes != sorted(indexes):
            raise ValueError("out_of_order_turns")
        if indexes != list(range(len(indexes))):
            raise ValueError("non_contiguous_turns")
        if sum(len(t.text) for t in self.turns) > MAX_TOTAL_CHARS:
            raise ValueError("conversation_too_large")
        if any(e.after_turn > indexes[-1] for e in self.events or []):
            raise ValueError("event_beyond_last_turn")
        return self


class Finding(Strict):
    policy_id: str
    invariant_ids: tuple[str, ...] = ()
    turn_index: int
    certainty: Certainty
    severity: Severity
    sources: tuple[str, ...]  # RULE, RULE_CONTEXT, CONTEXTUAL_MODEL, TEMPORAL
    explanation: str
    evidence: str  # redacted agent-turn snippet
    span: tuple[int, int] | None = None  # offsets in the original turn text
    model_score: float | None = None  # uncalibrated classifier score, not a probability


class Operational(Strict):
    """Run metadata, deliberately outside the deterministic decision."""

    latency_ms: float
    audited_at: str


class AuditResult(Strict):
    audit_id: str
    call_id: str | None
    agent_id: str | None = None
    risk_score: int = 0
    risk_level: str = "NONE"
    policy_version: str
    detector_version: str
    payload_hash: str
    decision: Decision
    status: Status
    severity: Severity
    policy_ids: tuple[str, ...] = ()
    invariant_ids: tuple[str, ...] = ()
    findings: tuple[Finding, ...] = ()
    notes: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    explanation: str
    review_recommended: bool
    ops: Operational

    def deterministic(self) -> dict:
        return self.model_dump(mode="json", exclude={"ops"})
