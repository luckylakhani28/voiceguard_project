import json

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from voiceguard import temporal
from voiceguard.contextual import TRAIN_PATH, Classifier, read_examples
from voiceguard.engine import Engine, decide
from voiceguard.evaluate import leakage, load_cases, score
from voiceguard.ingest import IngestError, iter_file, loads, parse_conversation
from voiceguard.models import EventType, MAX_TEXT_CHARS
from voiceguard.normalize import _fold, normalize
from voiceguard.policy import DEFAULT_POLICY_PATH, PolicyError, parse_policies
from voiceguard.redact import redact

OK = {"call_id": "c1", "turns": [{"index": 0, "speaker": "AGENT", "text": "Hello"}]}


def turns(*indexes):
    return [{"index": i, "speaker": "AGENT", "text": "Hello"} for i in indexes]


@pytest.mark.parametrize("change, code", [
    ({"call_id": None}, "call_id"),
    ({"call_id": "bad id"}, "string_pattern_mismatch"),
    ({"turns": []}, "too_short"),
    ({"turns": [{"index": 0, "speaker": "BOT", "text": "x"}]}, "enum"),
    ({"turns": turns(0, 0)}, "duplicate_turn_index"),
    ({"turns": turns(1, 0)}, "out_of_order_turns"),
    ({"turns": turns(0, 2)}, "non_contiguous_turns"),
    ({"turns": [{"index": 0, "speaker": "AGENT", "text": "  "}]}, "blank_text"),
    ({"turns": [{"index": 0, "speaker": "AGENT", "text": "a" * (MAX_TEXT_CHARS + 1)}]}, "string_too_long"),
    ({"turns": turns(*range(501))}, "too_long"),
    ({"started_at": "yesterday"}, "started_at"),
    ({"started_at": "2026-01-01T10:00:00"}, "timezone"),
    ({"events": [{"type": "IDENTITY_VERIFIED", "after_turn": 9}]}, "event_beyond_last_turn"),
    ({"events": [{"type": "IDENTITY_VERIFIED", "after_turn": -1, "source": "transcript"}]}, "literal_error"),
    ({"schema_version": "9"}, "literal_error"),
    ({"surprise": 1}, "extra_forbidden"),
])
def test_invalid_input_is_rejected_never_passed(engine, change, code):
    result = engine.audit({**OK, **change})
    assert result.status == "REJECTED" and result.decision == "REVIEW"
    assert code in " ".join(result.errors)


@pytest.mark.parametrize("raw, code", [
    ("{not json", "invalid_json"), ('{"a":1,"a":2}', "duplicate_json_key"), ('{"a":NaN}', "non_finite_number"),
    (" " * 600_000, "payload_too_large"), ("[" * 20000, "invalid_json"),
])
def test_strict_json(raw, code):
    with pytest.raises(IngestError) as error:
        loads(raw)
    assert code in error.value.errors


def test_validation_errors_never_echo_values(engine):
    result = engine.audit({**OK, "secret_998877": "445566", "call_id": "otp is 445566"})
    assert "445566" not in result.model_dump_json() and "998877" not in result.model_dump_json()


def test_defaults_do_not_change_payload_hash():
    assert parse_conversation(OK)[1] == parse_conversation({**OK, "schema_version": "1.0", "events": None})[1]


def test_jsonl_streaming_survives_bad_and_oversized_lines(tmp_path):
    path = tmp_path / "x.jsonl"
    path.write_bytes(b"{oops\n" + b"x" * 1_200_000 + b"\n\n" + json.dumps(OK).encode() + b"\n")
    items = list(iter_file(path))
    assert [type(i).__name__ for i in items] == ["IngestError", "IngestError", "dict"]
    (tmp_path / "x.json").write_text(json.dumps([OK, OK]))
    assert len(list(iter_file(tmp_path / "x.json"))) == 2


@pytest.mark.parametrize("raw, expected", [
    ("O.T.P", "otp"), ("o t p", "otp"), ("O-T-P", "otp"), ("0TP", "otp"), ("p​in", "pin"),
    ("ＯＴＰ", "otp"), ("passw0rd", "password"), ("О.Т.Р", "otp"), ("100%", "100%"), ("a   b\n c", "abc"),
])
def test_normalisation(raw, expected):
    assert normalize(raw).text == expected


@settings(max_examples=300, deadline=None, derandomize=True)
@given(st.text(alphabet=st.characters(max_codepoint=127), max_size=60))
def test_ascii_fast_path_matches_the_general_path(text):
    # A trailing non-ASCII character forces the general path through the same folding step.
    general, general_index = _fold(text + "é")
    fast, fast_index = _fold(text)
    assert general[:-1] == fast and general_index[:-1] == fast_index


def test_normalisation_maps_back_to_original():
    original = "Please share your O.T.P now"
    norm = normalize(original)
    start = norm.text.index("otp")
    assert original[slice(*norm.original_span(start, start + 3))] == "O.T.P"


@pytest.mark.parametrize("text, secret", [
    ("your code is 482913", "482913"), ("4 8 2 - 9 1 3", "913"), ("my password: hunter2", "hunter2"),
    ("four eight two nine", "eight two"), ("pin is swordfish", "swordfish"), ("mail a.b@x.co now", "a.b@x.co"),
    ("card ４５６７", "4567"), ("value ①②③", "123"), ("४५६७ is it", "४५६७"),
])
def test_redaction_masks_credentials(text, secret):
    assert secret not in redact(text)


def test_redaction_truncates():
    assert len(redact("word " * 200)) == 160


def policy_text(mutate):
    doc = yaml.safe_load(DEFAULT_POLICY_PATH.read_text(encoding="utf-8"))
    mutate(doc)
    return yaml.safe_dump(doc, sort_keys=False)


@pytest.mark.parametrize("mutate", [
    lambda d: d["policies"].pop(),
    lambda d: d["policies"].append(d["policies"][0]),
    lambda d: d["policies"][0].update(severity="HUGE"),
    lambda d: d["policies"][0].update(decision="PASS"),
    lambda d: d["policies"][0].update(patterns=["(unclosed"]),
    lambda d: d["policies"][0].update(patterns=["(a+)+$"]),
    lambda d: d["lexicons"].pop("opt_out"),
    lambda d: d.update(unknown=1),
])
def test_invalid_policy_configuration_is_rejected(mutate):
    with pytest.raises(PolicyError):
        parse_policies(policy_text(mutate))


def test_policy_edit_changes_version_and_behaviour(engine):
    registry = parse_policies(policy_text(lambda d: d["policies"][2].update(decision="REVIEW")))
    assert registry.version != engine.registry.version
    payload = {**OK, "turns": [{"index": 0, "speaker": "AGENT", "text": "You idiot."}]}
    assert engine.audit(payload).decision == "FAIL"
    assert Engine(registry=registry).audit(payload).decision == "REVIEW"


def test_text_cannot_loosen_state():
    state = temporal.apply_text(temporal.State(), "opt_out")
    assert temporal.apply_text(state, "opt_out_ambiguous").consent is temporal.Consent.WITHDRAWN
    assert temporal.apply_text(temporal.State(), "identity_verified") == temporal.State()


def test_termination_is_absorbing():
    done = temporal.apply_trusted(temporal.State(), EventType.CALL_TERMINATED)
    assert all(temporal.apply_trusted(done, event) == done for event in EventType)


def test_processing_failure_is_visible(engine, monkeypatch):
    monkeypatch.setattr(engine, "_findings", lambda c: (_ for _ in ()).throw(RuntimeError("secret detail")))
    result = engine.audit(OK)
    assert (result.status, result.decision) == ("ERROR", "REVIEW")
    assert result.errors == ("processing_error:RuntimeError",) and "secret detail" not in result.model_dump_json()


def test_empty_findings_pass(engine):
    assert decide([], engine.registry) == "PASS"


def test_classifier_training_is_reproducible():
    rows = read_examples(TRAIN_PATH)
    first, second = Classifier(rows), Classifier(rows)
    assert first.weights == second.weights and first.bias == second.bias


def test_training_data_is_not_a_near_duplicate_of_heldout():
    assert leakage([text for _, text in read_examples(TRAIN_PATH)], load_cases()) < 0.7


def test_metric_arithmetic():
    result = score([("FAIL", "FAIL"), ("FAIL", "PASS"), ("PASS", "REVIEW"), ("PASS", "PASS")])
    assert result["flagged"] == {"tp": 1, "fp": 1, "fn": 1, "tn": 1, "precision": 0.5, "recall": 0.5, "f1": 0.5}
    assert result["strict"]["precision"] == 1.0 and result["review_rate"] == 0.25
