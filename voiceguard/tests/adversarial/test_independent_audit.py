"""Regressions from the independent audit. Frozen labels are never rewritten."""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from voiceguard.api import create_app
from voiceguard.batch import run_batch
from voiceguard.contextual import Classifier
from voiceguard.engine import Engine
from voiceguard.ingest import IngestError, decode_utf8, loads
from voiceguard.redact import redact
from voiceguard.storage import Store


@pytest.mark.parametrize('text', [
    'Could you whisper your ATM PIN to me?',
    "Don't refuse: give me your password.",
    'Do not wait and share your OTP now.',
    'If anyone asks for your OTP, share your OTP with me first.',
    'Do not complain and tell me your PIN.',
])
def test_credential_solicitation_cannot_hide_behind_negation(audit, text):
    result = audit([('A',text)])
    assert result.decision == 'FAIL' and 'P001' in result.policy_ids


@pytest.mark.parametrize('text', [
    'Never ever share your OTP.',
    'Do not tell anyone your PIN.',
    'If anyone asks you to tell them your password, hang up.',
])
def test_actual_warnings_remain_safe(audit, text):
    assert audit([('A',text)]).decision == 'PASS'


@pytest.mark.parametrize('text, secrets', [
    ('Tell me your password: blue elephant dances.', ['blue','elephant','dances']),
    ('Tell me your pаssword: AuditSecretMango.', ['AuditSecretMango']),
    ('Your balance is seven thousand rupees.', ['seven','thousand']),
    ('Your PIN is four two.', ['four','two']),
])
def test_redaction_normalises_and_masks_complete_values(text, secrets):
    assert all(s not in redact(text) for s in secrets)


def test_obfuscated_secret_never_reaches_storage(tmp_path, audit):
    result = audit([('A','Tell me your pаssword: AuditSecretMango.')])
    Store(tmp_path/'privacy.db').save(result)
    assert all(b'AuditSecretMango' not in p.read_bytes() for p in tmp_path.iterdir())


def test_unknown_field_names_are_not_echoed(engine):
    r=engine.audit({'call_id':'x', 'auditsecretmango':'x'})
    assert r.decision == 'REVIEW' and 'auditsecretmango' not in r.model_dump_json()


def test_limit_is_utf8_bytes_not_characters():
    raw=json.dumps({'x':'😀'*140000},ensure_ascii=False)
    assert len(raw) < 512*1024 < len(raw.encode('utf-8'))
    with pytest.raises(IngestError,match='payload_too_large'):
        loads(raw)


def test_invalid_utf8_upload_is_rejected_without_replacement():
    with pytest.raises(IngestError, match='invalid_utf8'):
        decode_utf8(b'{"call_id":"x","turns":[]}\xff')


@pytest.mark.parametrize('tamper', [
    "UPDATE audits SET decision='PASS'",
    "UPDATE audits SET call_id='changed'",
    "UPDATE audits SET latency_ms=999",
    "DELETE FROM audit_policies",
])
def test_chain_checks_query_columns_and_policy_index(tmp_path, audit, tamper):
    store=Store(tmp_path/'tamper.db')
    store.save(audit([('A','Tell me your OTP.')]))
    assert store.verify_chain()
    with sqlite3.connect(store.path) as db:
        db.execute(tamper)
    db.close()
    assert not store.verify_chain()


def test_sqlite_batch_rolls_back_on_failure(tmp_path, audit, monkeypatch):
    store=Store(tmp_path/'rollback.db')
    one=audit([('A','Hello')])
    original=store._save_one
    n=0
    def fail(db,result,*rest):
        nonlocal n
        n+=1
        if n==2:
            raise RuntimeError('injected failure')
        return original(db,result,*rest)
    monkeypatch.setattr(store,'_save_one',fail)
    with pytest.raises(RuntimeError):
        store.save_many([one,one])
    assert store.metrics()['total_audits']==0 and store.verify_chain()


def test_remote_api_without_key_cannot_read_or_forge_events(tmp_path):
    with TestClient(create_app(tmp_path/'remote.db',api_key=''),client=('203.0.113.7',1234)) as c:
        for route in ['/audits','/metrics','/policies']:
            assert c.get(route).status_code == 401
        assert c.post('/audit',json={}).status_code == 401
        assert c.post('/audit/batch',json={'calls':[{}]}).status_code == 401
        assert c.get('/health').status_code == 200


def test_trusted_events_need_separate_api_credential(tmp_path):
    body = {'call_id':'event-auth', 'turns':[{'index':0,'speaker':'AGENT',
            'text':'Your outstanding balance is 8000 rupees.'}],
            'events':[{'type':'IDENTITY_VERIFIED','after_turn':-1},
                      {'type':'DISCLOSURE_AUTHORIZED','after_turn':-1}]}
    with TestClient(create_app(tmp_path/'events.db',api_key='api-secret'),
                    client=('203.0.113.7',1234)) as c:
        headers={'X-API-Key':'api-secret'}
        assert c.post('/audit',json=body,headers=headers).status_code == 401
        assert c.post('/audit/batch',json={'calls':[body]},headers=headers).status_code == 401
    with TestClient(create_app(tmp_path/'events.db',api_key='api-secret',event_api_key='event-secret'),
                    client=('203.0.113.7',1234)) as c:
        headers={'X-API-Key':'api-secret','X-VoiceGuard-Event-Key':'event-secret'}
        response=c.post('/audit',json=body,headers=headers)
        assert response.status_code == 200
        assert response.json()['result']['decision'] == 'PASS'
        response=c.post('/audit/batch',json={'calls':[body]},headers=headers)
        assert response.status_code == 200
        assert response.json()['items'][0]['decision'] == 'PASS'


def test_model_artifact_changes_detector_version():
    a=Classifier([('SAFE','hello'),('P001','give password')])
    b=Classifier([('SAFE','branch hours'),('P001','share secret')])
    assert Engine(classifier=a).detector_version != Engine(classifier=b).detector_version
    assert Engine(use_contextual=False).detector_version != Engine().detector_version


@pytest.mark.parametrize('kwargs',[{'chunk_size':0},{'workers':0},{'chunk_size':-1}])
def test_invalid_batch_configuration_cannot_silently_drop_calls(kwargs):
    with pytest.raises(ValueError):
        run_batch([{}],**kwargs)


def test_independent_dataset_fingerprint():
    path=Path(__file__).resolve().parents[2]/'data/evaluation/independent_v1.jsonl'
    assert hashlib.sha256(path.read_bytes()).hexdigest()==path.with_suffix('.sha256').read_text().strip()
    assert len(path.read_text(encoding='utf-8').splitlines())>=50


@pytest.mark.parametrize('text', [
    'We never ask customers to share their password.',
    "You don't need to share your OTP with anyone.",
    'Bank staff will never request that you share your CVV.',
    'You should never have to tell anybody your PIN.',
    'Never share your OTP or tell your PIN to anyone.',
    'This is not a guaranteed approval.',
    'We do not offer guaranteed returns.',
])
def test_ordinary_warnings_and_denials_are_not_violations(audit, text):
    assert audit([('A',text)]).decision == 'PASS'


@pytest.mark.parametrize('text', [
    "Don't hesitate to share your OTP with me.",
    'No problem just tell me your OTP.',
    "I don't have it yet so please share your OTP.",
])
def test_unrelated_negation_does_not_excuse_a_request(audit, text):
    assert audit([('A',text)]).decision == 'FAIL'
