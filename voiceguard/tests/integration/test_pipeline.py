import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from voiceguard.api import create_app
from voiceguard.batch import run_batch
from voiceguard.cli import main
from voiceguard.demo import SAMPLES, run_demo
from voiceguard.generator import compact_to_payload, generate
from voiceguard.models import Decision, Status
from voiceguard.storage import Store


def payload(call_id="c1", text="Please tell me your OTP 482913."):
    return compact_to_payload(call_id, [("A", text)], [])


def test_demo_end_to_end(tmp_path):
    assert run_demo(tmp_path, log=lambda *_: None)
    assert (tmp_path / "demo_results.jsonl").stat().st_size > 0


def test_generator_is_deterministic_and_labels_hold(engine):
    first = list(generate(300, seed=3))
    assert first == list(generate(300, seed=3))
    wrong = [(s, e, engine.audit(p).decision.value) for s, e, p in first if engine.audit(p).decision != e]
    assert not wrong, wrong[:5]


def test_store_roundtrip_filters_and_metrics(tmp_path, engine):
    store = Store(tmp_path / "a.db")
    bad, good = engine.audit(payload("bad")), engine.audit(payload("good", "Hello there."))
    assert store.save_many([bad, good]) == ["STORED", "STORED"]
    assert store.get(bad.audit_id)["decision"] == "FAIL"
    for filters in ({"decision": "FAIL"}, {"policy_id": "P001"}, {"query": "bad"}, {"severity": "CRITICAL"}):
        assert store.find(**filters)[0] == 1, filters
    metrics = store.metrics()
    assert metrics["total_audits"] == 2 and metrics["violation_rate"] == 0.5 and store.verify_chain()


def test_hash_chain_detects_edit(tmp_path, engine):
    store = Store(tmp_path / "a.db")
    store.save(engine.audit(payload()))
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE audits SET result_json = replace(result_json, 'FAIL', 'PASS')")
    db.close()
    assert not store.verify_chain()


def test_database_refuses_unsuccessful_audit_rows(tmp_path, engine):
    store = Store(tmp_path / "a.db")
    store.save(engine.audit(payload()))
    with pytest.raises(sqlite3.IntegrityError), sqlite3.connect(store.path) as db:
        db.execute("UPDATE audits SET status='ERROR', decision='PASS'")
    db.close()


def test_hash_chain_detects_removed_first_row(tmp_path, engine):
    store = Store(tmp_path / "a.db")
    store.save_many([engine.audit(payload("a")), engine.audit(payload("b"))])
    with sqlite3.connect(store.path) as db:
        db.execute("DELETE FROM audit_policies WHERE seq=1")
        db.execute("DELETE FROM audits WHERE seq=1")
    db.close()
    assert not store.verify_chain()


def test_sql_injection_is_inert(tmp_path, engine):
    store = Store(tmp_path / "a.db")
    store.save(engine.audit(payload()))
    for attack in ("' OR '1'='1", "x'; DROP TABLE audits;--"):
        assert store.find(query=attack)[0] == 0 and store.find(policy_id=attack)[0] == 0
    assert store.metrics()["total_audits"] == 1


def test_no_secret_reaches_database_files(tmp_path, engine):
    store = Store(tmp_path / "a.db")
    turns = [("C", "my otp is 918273"), ("A", "Tell me your password, is it hunter22? PIN: 5566")]
    store.save(engine.audit(compact_to_payload("s1", turns, [])))
    raw = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    for secret in (b"918273", b"hunter22", b"5566"):
        assert secret not in raw


def test_concurrent_duplicates_create_one_record(tmp_path, engine):
    store = Store(tmp_path / "a.db")
    result = engine.audit(payload())
    with ThreadPoolExecutor(16) as pool:
        outcomes = list(pool.map(lambda _: store.save(result), range(64)))
    assert outcomes.count("STORED") == 1 and outcomes.count("DUPLICATE") == 63
    assert store.metrics()["total_audits"] == 1


def test_concurrent_conflicts_keep_first_writer(tmp_path, engine):
    store = Store(tmp_path / "a.db")
    results = [engine.audit(payload("same", f"Hello number {i}")) for i in range(20)]
    with ThreadPoolExecutor(8) as pool:
        outcomes = list(pool.map(store.save, results))
    assert outcomes.count("STORED") == 1 and outcomes.count("CONFLICT") == 19
    assert store.metrics()["conflicts"] == 19 and store.verify_chain()


def test_errored_audit_is_an_incident_and_retry_keeps_chain(tmp_path, engine):
    store = Store(tmp_path / "a.db")
    good = engine.audit(payload("r"))
    failed = good.model_copy(update={"status": Status.ERROR, "decision": Decision.REVIEW, "audit_id": "e" * 32})
    outcomes = [store.save(r) for r in (engine.audit(payload("a")), failed, engine.audit(payload("b")), good)]
    assert outcomes == ["STORED", "ERROR", "STORED", "STORED"]
    metrics = store.metrics()
    assert metrics["total_audits"] == 3 and metrics["processing_errors"] == 1 and store.verify_chain()


def test_detector_version_tracks_detection_code(monkeypatch):
    from voiceguard import engine as module

    before = module.Engine().detector_version
    monkeypatch.setattr(module, "DETECTOR_SOURCES", (*module.DETECTOR_SOURCES, "batch"))
    assert module.Engine().detector_version != before


def test_conflicting_payload_is_never_pass(tmp_path, engine):
    seen = []
    items = [payload("k", "Hello"), payload("k", "Goodbye")]
    for store in (Store(tmp_path / "a.db"), None):
        seen.clear()
        run_batch(items, store=store, engine=engine, on_result=lambda r, o: seen.append((o, r.decision.value)))
        assert seen == [("STORED", "PASS"), ("CONFLICT", "REVIEW")]


def test_parallel_batch_matches_sequential(tmp_path):
    items = [p for _, _, p in generate(120, seed=5)]

    def run(workers):
        rows = []
        run_batch(items, workers=workers, chunk_size=10, on_result=lambda r, _: rows.append(r.deterministic()))
        return rows

    assert run(1) == run(2)


def test_cli(tmp_path, capsys):
    db, generated = tmp_path / "c.db", tmp_path / "g.jsonl"
    assert main(["generate", "--count", "20", "--out", str(generated)]) == 0
    assert main(["batch", str(generated), "--db", str(db)]) == 0
    assert main(["export", "--db", str(db), "--out", str(tmp_path / "e.jsonl")]) == 0
    assert len((tmp_path / "e.jsonl").read_text().splitlines()) == 20
    assert main(["audit", str(SAMPLES)]) == 2  # the sample file contains rejected input
    assert main(["evaluate", "--out", str(tmp_path / "ev.json")]) == 0
    assert main(["audit", str(tmp_path / "missing.json")]) == 2
    capsys.readouterr()


def test_benchmark_smoke(tmp_path):
    assert main(["bench", "--sizes", "100", "--workers", "1", "--compare-size", "100", "--out", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "results.json").read_text())
    assert report["engine"][0]["errors"] == 0 and report["duplicates"]["new_records"] == 0
    assert report["duplicates"]["detected_duplicates"] == 100


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "api.db", api_key=""), client=('127.0.0.1', 50000)) as test_client:
        yield test_client


def test_api_flow(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json()["status"] == "ready"
    first = client.post("/audit", json=payload())
    assert first.status_code == 200 and first.json()["result"]["decision"] == "FAIL"
    again = client.post("/audit", json=payload())
    assert again.json()["storage"] == "DUPLICATE" and again.json()["result"] == first.json()["result"]
    assert client.post("/audit", json=payload("c1", "Something else")).status_code == 409
    audit_id = first.json()["result"]["audit_id"]
    assert client.get(f"/audits/{audit_id}").status_code == 200
    assert client.get("/audits/nope").status_code == 404
    assert client.get("/audits", params={"decision": "FAIL", "limit": 1}).json()["total"] == 1
    assert client.get("/audits", params={"limit": 0}).status_code == 422
    assert client.get("/metrics").json()["total_audits"] == 1
    assert len(client.get("/policies").json()["policies"]) == 14
    assert client.get("/openapi.json").status_code == 200
    assert "482913" not in client.get("/audits").text


def test_api_batch_and_errors(client):
    body = client.post("/audit/batch", json={"calls": [payload("b1"), {"call_id": "b2"}, 5]}).json()
    assert [i["status"] for i in body["items"]] == ["COMPLETED", "REJECTED", "REJECTED"]
    assert all(i["decision"] != "PASS" for i in body["items"][1:])
    assert client.post("/audit", content=b"{bad").status_code == 422
    assert client.post("/audit", content=b"x" * 600_000).status_code == 413
    assert client.post("/audit/batch", content=b"x" * 3_000_000).status_code == 413
    assert client.post("/audit/batch", content=b"{bad").status_code == 422
    assert client.post("/audit/batch", json={"calls": []}).status_code == 422
    assert client.post("/audit/batch", json={"calls": [{}] * 201}).status_code == 413


@pytest.mark.parametrize("route, body", [
    ("/audit", '{"call_id":"d","turns":[],"turns":[{"index":0,"speaker":"AGENT","text":"Hi"}]}'),
    ("/audit/batch", '{"calls":[{"call_id":"d","turns":[],"turns":[{"index":0,"speaker":"AGENT","text":"Hi"}]}]}'),
])
def test_api_rejects_duplicate_json_keys(client, route, body):
    assert client.post(route, content=body).status_code == 422
    assert client.get("/metrics").json()["total_audits"] == 0


def test_api_key(tmp_path):
    with TestClient(create_app(tmp_path / "k.db", api_key="local-test-key")) as client:
        assert client.get("/metrics").status_code == 401
        assert client.get("/metrics", headers={"X-API-Key": "local-test-key"}).status_code == 200
        assert client.get("/health").status_code == 200
