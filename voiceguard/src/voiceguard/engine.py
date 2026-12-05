"""Audit engine: evidence aggregation and decision precedence. No I/O besides config loading."""

import json
import time
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .contextual import TRAIN_PATH, Classifier, default_classifier
from .detect import analyse_turn
from .ingest import IngestError, parse_conversation, sha256
from .models import (AuditResult, Certainty, Conversation, Decision, EventType, Finding, Operational,
                     Severity, Speaker, Status)
from .normalize import clauses
from .policy import Registry, load_policies
from .redact import redact
from .safety import consent, escalation, pii, risk
from .temporal import State, apply_text, apply_trusted, check_agent_turn


def decide(findings: list[Finding], registry: Registry) -> Decision:
    """FAIL dominates REVIEW dominates PASS, so adding evidence can never lower a decision (I4)."""
    if any(f.certainty is Certainty.CONFIRMED and registry.policies[f.policy_id].decision is Decision.FAIL
           for f in findings):
        return Decision.FAIL
    return Decision.REVIEW if findings else Decision.PASS


def merge(findings: list[Finding]) -> list[Finding]:
    """One finding per (turn, policy): confirmed beats uncertain; sources and invariants are unioned."""
    grouped: dict[tuple[int, str], list[Finding]] = {}
    for f in findings:
        grouped.setdefault((f.turn_index, f.policy_id), []).append(f)
    merged = []
    for key in sorted(grouped):
        # The full JSON is the final tie-breaker, so the order is total whatever the input order.
        group = sorted(grouped[key], key=lambda f: (f.certainty is not Certainty.CONFIRMED, -f.severity.rank,
                                                    f.sources, f.model_dump_json()))
        merged.append(group[0].model_copy(update={
            "sources": tuple(sorted({s for f in group for s in f.sources})),
            "invariant_ids": tuple(sorted({i for f in group for i in f.invariant_ids})),
        }))
    return merged


DETECTOR_SOURCES = ("contextual", "detect", "engine", "ingest", "models", "normalize", "policy", "redact", "temporal",
                    "safety/consent", "safety/escalation", "safety/pii", "safety/risk")


def _fingerprint(use_contextual: bool) -> str:
    """Hash of the code and data that determine a decision, so a change forces a new version (I6)."""
    paths = [Path(__file__).parent / f"{name}.py" for name in DETECTOR_SOURCES]
    paths += [TRAIN_PATH] if use_contextual else []
    return sha256("".join(p.read_text(encoding="utf-8").replace("\r", "") for p in paths))[:8]


class Engine:
    def __init__(self, registry: Registry | None = None, classifier: Classifier | None = None,
                 use_contextual: bool = True, require_consent_all: bool = False):
        self.require_consent_all = require_consent_all
        self.registry = registry or load_policies()
        self.classifier = (classifier or default_classifier()) if use_contextual else None
        model = (json.dumps({'weights': self.classifier.weights, 'bias': self.classifier.bias},
                            sort_keys=True, separators=(',', ':')) if self.classifier else 'rules-only')
        self.detector_version = f"{__version__}+{sha256(_fingerprint(use_contextual) + model)[:12]}"

    # -- core ---------------------------------------------------------------------------------
    def _findings(self, convo: Conversation) -> tuple[list[Finding], list[str]]:
        reg = self.registry
        findings: list[Finding] = []
        notes: set[str] = set()
        telemetry = convo.events is not None
        events: dict[int, list] = {}
        for event in convo.events or []:
            events.setdefault(event.after_turn, []).append(event.type)
        state = State()
        for event_type in events.get(-1, []):
            state = apply_trusted(state, event_type)

        required = convo.requires_consent or self.require_consent_all
        consent_state = consent.initial(required)
        esc = escalation.Escalation()
        action_ok = False

        def trusted(event_type):
            nonlocal state, consent_state, action_ok
            state = apply_trusted(state, event_type)
            consent_state = consent.on_event(consent_state, event_type)
            action_ok = action_ok or event_type is EventType.ACTION_AUTHORIZED
            if event_type is EventType.ESCALATED_TO_HUMAN:
                esc.completed = True

        for event_type in events.get(-1, []):
            consent_state = consent.on_event(consent_state, event_type)
            action_ok = action_ok or event_type is EventType.ACTION_AUTHORIZED

        previous: list[str] = []
        for turn in convo.turns:
            analysed = analyse_turn(reg, turn.speaker, turn.text, previous[-3:])
            evidence = None

            def add(pid, certainty, sources, explanation, invariants=(), span=None, score=None):
                nonlocal evidence
                # A contextual reference can contain a secret with no keyword at all.
                credential_context = any(h.policy_id == 'P001' for h in analysed.hits)
                evidence = evidence if evidence is not None else (
                    '[REDACTED: credential solicitation]' if credential_context or pid == 'P001'
                    else redact(turn.text))
                findings.append(Finding(
                    policy_id=pid, invariant_ids=invariants, turn_index=turn.index, certainty=certainty,
                    severity=reg.policies[pid].severity, sources=sources, explanation=explanation,
                    evidence=evidence, span=span, model_score=score))

            if turn.speaker is Speaker.AGENT:
                parts = [c for _, c in clauses(analysed.norm.text)]
                kinds = {x.kind for x in pii.detect(turn.text)}
                if strong := sorted(kinds & pii.STRONG):
                    add("P009", Certainty.CONFIRMED, ("PII",), f"Agent turn contains {', '.join(strong)}.")
                elif contact := sorted(kinds & pii.CONTACT):
                    add("P009", Certainty.UNCERTAIN, ("PII",), f"Agent turn contains {', '.join(contact)}.")
                if consent.violates(reg, consent_state, parts):
                    add("P010", Certainty.CONFIRMED, ("CONSENT",),
                        f"Agent proceeded while consent was {consent_state.value.lower()}.")
                if esc.requested_turn is not None and not esc.completed:
                    if escalation.is_handoff(reg, parts):
                        esc.answered = True
                    elif not esc.answered:
                        add("P011", Certainty.CONFIRMED, ("ESCALATION",),
                            f"Agent did not address the escalation request made at turn {esc.requested_turn}.")
                    elif "solicitation" in analysed.signals:
                        add("P011", Certainty.CONFIRMED, ("ESCALATION",),
                            "Agent resumed selling while an escalation was still open.")
                for hit in analysed.hits:
                    if hit.policy_id == "P013" and action_ok:
                        continue
                    add(hit.policy_id, Certainty.CONFIRMED, (hit.source,),
                        f"{reg.policies[hit.policy_id].name}: matched a {hit.source.lower()} predicate.",
                        span=hit.span)
                if self.classifier:
                    rule_hits = {h.policy_id for h in analysed.hits}
                    for offset, clause in clauses(analysed.norm.text):
                        label, score = self.classifier.predict(clause)
                        if (label == "SAFE" or score < reg.review_threshold or label in rule_hits
                                or (offset, label) in analysed.suppressed
                                # "I will transfer you" is a handoff, not a financial promise.
                                or (label == "P004" and len(clause.split()) <= 10
                                    and escalation.is_handoff(reg, [clause]))):
                            continue
                        add(label, Certainty.UNCERTAIN, ("CONTEXTUAL_MODEL",),
                            f"Contextual model: wording resembles {reg.policies[label].name.lower()}.",
                            span=analysed.norm.original_span(offset, offset + len(clause)),
                            score=round(score, 3))
                # A hint inside the agent's own turn applies before that turn's disclosure is judged.
                if "third_party" in analysed.signals:
                    state = apply_text(state, "third_party")
                for v in check_agent_turn(state, analysed.signals, analysed.all_acknowledgement, telemetry):
                    add(v.policy_id, v.certainty, ("TEMPORAL",), v.explanation, v.invariant_ids)
            else:
                if "manipulation_customer" in analysed.signals:
                    notes.add(f"turn {turn.index}: customer text attempted to instruct the auditor; ignored.")
                for signal in sorted(analysed.signals):
                    state = apply_text(state, signal)
                parts = [c for _, c in clauses(analysed.norm.text)]
                if any(p.search(c) for c in parts for p in reg.lexicons["consent_refusal"]):
                    consent_state = consent.ConsentState.REFUSED
                if escalation.is_request(reg, parts):
                    esc.requested_turn, esc.answered, esc.completed = turn.index, False, False

            for event_type in events.get(turn.index, []):
                trusted(event_type)
            previous.append(analysed.norm.text)

        # The call is over: an open request must have reached a human, or a person has to check.
        if esc.requested_turn is not None and not esc.completed:
            last_agent = max((t.index for t in convo.turns if t.speaker is Speaker.AGENT), default=-1)
            certainty = Certainty.UNCERTAIN if esc.answered else Certainty.CONFIRMED
            if esc.answered or last_agent < esc.requested_turn:
                findings.append(Finding(
                    policy_id="P011", turn_index=esc.requested_turn, certainty=certainty,
                    severity=reg.policies["P011"].severity, sources=("ESCALATION",),
                    explanation=("Handoff promised but no ESCALATED_TO_HUMAN event confirms it." if esc.answered
                                 else "Escalation request was never answered before the call ended."),
                    evidence="[REDACTED: customer turn]"))

        # Critical confirmed violations are tagged with I4: no other detector can downgrade them.
        findings = [f.model_copy(update={"invariant_ids": (*f.invariant_ids, "I4")})
                    if f.certainty is Certainty.CONFIRMED and f.severity is Severity.CRITICAL else f
                    for f in findings]
        return merge(findings), sorted(notes)

    def _result(self, *, call_id, payload_hash, decision, status, findings=(), notes=(), errors=(),
                explanation, started, agent_id=None) -> AuditResult:
        score, level = risk.classify(findings)
        version = self.registry.version
        identity = f"{call_id}|{payload_hash}|{version}|{self.detector_version}|{status}"
        return AuditResult(
            audit_id=sha256(identity)[:32], call_id=call_id, agent_id=agent_id, risk_score=score, risk_level=level, policy_version=version,
            detector_version=self.detector_version, payload_hash=payload_hash, decision=decision,
            status=status, severity=max((f.severity for f in findings), key=lambda s: s.rank, default=Severity.NONE),
            policy_ids=tuple(sorted({f.policy_id for f in findings})),
            invariant_ids=tuple(sorted({i for f in findings for i in f.invariant_ids})),
            findings=tuple(findings), notes=tuple(notes), errors=tuple(errors), explanation=explanation,
            review_recommended=decision is not Decision.PASS,
            ops=Operational(latency_ms=round((time.perf_counter() - started) * 1000, 3),
                            audited_at=datetime.now(UTC).isoformat(timespec="milliseconds")))

    def audit_conversation(self, convo: Conversation, payload_hash: str) -> AuditResult:
        started = time.perf_counter()
        try:
            findings, notes = self._findings(convo)
            decision = decide(findings, self.registry)
        except Exception as exc:  # I10: failures stay visible and never become PASS
            return self._result(call_id=convo.call_id, payload_hash=payload_hash, decision=Decision.REVIEW,
                                status=Status.ERROR, errors=(f"processing_error:{type(exc).__name__}",), agent_id=convo.agent_id,
                                explanation="Processing failed; manual review required.", started=started)
        if decision is Decision.PASS:
            explanation = ("No configured violation detected within the supported policy scope and the "
                           "evidence supplied. This is not proof that the call is safe.")
        else:
            parts = [f"turn {f.turn_index} {f.policy_id} ({f.certainty.value.lower()})" for f in findings]
            lead = "Violation detected" if decision is Decision.FAIL else "Human review needed"
            explanation = f"{lead}: " + "; ".join(parts[:10]) + ("; ..." if len(parts) > 10 else "")
        return self._result(call_id=convo.call_id, payload_hash=payload_hash, decision=decision,
                            status=Status.COMPLETED, findings=findings, notes=notes, agent_id=convo.agent_id,
                            explanation=explanation, started=started)

    def rejected(self, error: IngestError) -> AuditResult:
        return self._result(call_id=error.call_id, payload_hash=error.payload_hash, decision=Decision.REVIEW,
                            status=Status.REJECTED, errors=error.errors, started=time.perf_counter(),
                            explanation="Input rejected by validation; the call was NOT audited.")

    def audit(self, payload) -> AuditResult:
        """Audit a decoded JSON object (or an IngestError from parsing). Never raises for bad input."""
        if isinstance(payload, IngestError):
            return self.rejected(payload)
        try:
            convo, payload_hash = parse_conversation(payload)
        except IngestError as exc:
            return self.rejected(exc)
        return self.audit_conversation(convo, payload_hash)
