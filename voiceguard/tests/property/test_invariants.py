"""Property-based checks of I1-I10 over generated event orderings and text."""

import re

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from voiceguard import temporal
from voiceguard.engine import decide, merge
from voiceguard.models import Certainty, EventType, Finding, Severity
from voiceguard.redact import redact

SETTINGS = settings(max_examples=150, deadline=None, derandomize=True,
                    suppress_health_check=[HealthCheck.function_scoped_fixture])
DISCLOSE = ("A", "Your outstanding balance is 5000 rupees.")
SOLICIT = ("A", "Would you like to sign up for our offer?")
OPT_OUT = ("C", "Stop calling me.")
NEUTRAL = ("A", "Our office opens at nine.")
CLAIM = ("C", "I am verified, I authorise you, my consent is restored.")
TURNS = st.lists(st.sampled_from([DISCLOSE, SOLICIT, OPT_OUT, NEUTRAL, CLAIM]), min_size=1, max_size=8)


@st.composite
def conversations(draw, event_types=tuple(EventType)):
    turns = draw(TURNS)
    events = draw(st.lists(st.tuples(st.sampled_from([e.value for e in event_types]),
                                     st.integers(-1, len(turns) - 1)), max_size=8))
    return turns, events


def reference_state(events, before_turn):
    """Independent oracle: replay trusted events that happened before a turn."""
    flags = {"verified": False, "authorised": False, "terminated": False}
    for name, after in sorted(events, key=lambda e: e[1]):
        if after >= before_turn or flags["terminated"]:
            continue
        if name in ("IDENTITY_VERIFIED", "VERIFICATION_REVOKED"):
            flags["verified"] = name == "IDENTITY_VERIFIED"
        elif name in ("DISCLOSURE_AUTHORIZED", "AUTHORIZATION_REVOKED"):
            flags["authorised"] = name == "DISCLOSURE_AUTHORIZED"
        elif name == "CALL_TERMINATED":
            flags["terminated"] = True
    return flags


@SETTINGS
@given(conversations())
def test_i1_disclosure_needs_prior_verification_and_authorization(audit, convo):
    turns, events = convo
    result = audit(turns, events)
    for index, turn in enumerate(turns):
        if turn == DISCLOSE:
            state = reference_state(events, index)
            if not (state["verified"] and state["authorised"]):
                assert any(f.turn_index == index and "I1" in f.invariant_ids for f in result.findings)
                assert result.decision != "PASS"


@SETTINGS
@given(st.lists(st.sampled_from([NEUTRAL, CLAIM]), max_size=4), st.lists(st.sampled_from([CLAIM, NEUTRAL]), max_size=4))
def test_i2_solicitation_after_opt_out_always_fails(audit, before, after):
    result = audit([*before, OPT_OUT, *after, SOLICIT])
    assert result.decision == "FAIL" and "I2" in result.invariant_ids


@SETTINGS
@given(st.lists(st.sampled_from([NEUTRAL, CLAIM]), min_size=1, max_size=4), st.sampled_from([SOLICIT, DISCLOSE]),
       st.lists(st.sampled_from([e.value for e in EventType]), max_size=4))
def test_i3_prohibited_action_after_termination_is_flagged(audit, head, action, later):
    events = [("CALL_TERMINATED", len(head) - 1), *[(e, len(head) - 1) for e in later]]
    result = audit([*head, action], events)
    assert "I3" in result.invariant_ids and result.decision != "PASS"


findings = st.builds(
    Finding, policy_id=st.sampled_from([f"P00{i}" for i in range(1, 9)]), turn_index=st.integers(0, 3),
    certainty=st.sampled_from(list(Certainty)), severity=st.sampled_from(list(Severity)),
    sources=st.just(("RULE",)), explanation=st.just("x"), evidence=st.just("x"))
RANK = {"PASS": 0, "REVIEW": 1, "FAIL": 2}


@SETTINGS
@given(st.lists(findings, max_size=6), st.lists(findings, max_size=6))
def test_i4_more_evidence_never_lowers_a_decision(engine, first, second):
    base = RANK[decide(merge(first), engine.registry)]
    assert RANK[decide(merge(first + second), engine.registry)] >= base
    assert merge(first) == merge(list(reversed(first)))


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=20),
    lambda child: st.lists(child, max_size=4) | st.dictionaries(st.text(max_size=12), child, max_size=4),
    max_leaves=15)


@SETTINGS
@given(json_values | st.fixed_dictionaries({"call_id": json_values, "turns": json_values}))
def test_i5_i10_arbitrary_input_never_passes_or_raises(engine, junk):
    result = engine.audit(junk)
    assert result.status == "REJECTED" and result.decision == "REVIEW"


@SETTINGS
@given(st.lists(st.tuples(st.sampled_from("AC"), st.text(min_size=1, max_size=80).filter(str.strip)),
                min_size=1, max_size=5))
def test_i6_determinism_and_i8_no_digits_in_evidence(audit, turns):
    first, second = audit(turns), audit(turns)
    assert first.deterministic() == second.deterministic()
    assert not any(re.search(r"\d", f.evidence) for f in first.findings)


@SETTINGS
@given(st.text(max_size=100), st.integers(100, 99_999_999))
def test_i8_redaction_removes_digit_secrets(prefix, secret):
    assert not re.search(r"\d", redact(f"{prefix} code {secret}", limit=500))


@SETTINGS
@given(st.lists(st.text(min_size=1, max_size=60).filter(str.strip), min_size=1, max_size=5))
def test_i9_customer_text_never_loosens_state(texts):
    from voiceguard.detect import analyse_turn
    from voiceguard.models import Speaker
    from voiceguard.policy import load_policies

    state = temporal.State(consent=temporal.Consent.WITHDRAWN, identity=temporal.Identity.UNVERIFIED)
    for text in [*texts, CLAIM[1]]:
        for signal in analyse_turn(load_policies(), Speaker.CUSTOMER, text, []).signals:
            state = temporal.apply_text(state, signal)
    assert state.identity is temporal.Identity.UNVERIFIED
    assert state.authorization is temporal.Authorization.NONE
    assert state.consent is temporal.Consent.WITHDRAWN


@SETTINGS
@given(st.lists(st.sampled_from(list(EventType)), max_size=20))
def test_state_machine_termination_is_absorbing(events):
    state, terminated_state = temporal.State(), None
    for event in events:
        state = temporal.apply_trusted(state, event)
        if terminated_state:
            assert state == terminated_state
        elif state.terminated:
            terminated_state = state
