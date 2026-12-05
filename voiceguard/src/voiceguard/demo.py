"""End-to-end demonstration: policies -> samples -> audit -> invariant checks -> persist -> export."""

import json
import re
import tempfile
import time
from pathlib import Path

from . import HOME
from .batch import run_batch
from .engine import Engine
from .ingest import iter_file
from .storage import Store

SAMPLES = HOME / "data" / "samples" / "demo.jsonl"
EXPECTED = HOME / "data" / "samples" / "demo_expected.json"
SECRETS = ("482913", "7731")  # synthetic secrets planted in the samples; must never be persisted


def run_demo(out_dir: Path, log=print) -> bool:
    started = time.perf_counter()
    engine = Engine()
    log(f"Policies: {len(engine.registry.policies)} loaded, version {engine.registry.version}")
    out_dir.mkdir(parents=True, exist_ok=True)
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    checks: dict[str, bool] = {}

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        store = Store(Path(tmp) / "demo.db")  # fresh each run so outcomes are reproducible
        rows: list = []
        counts = run_batch(iter_file(SAMPLES), store=store, engine=engine,
                           on_result=lambda r, o: rows.append((r, o)))
        log(f"\n{'call_id':<28}{'decision':<9}{'status':<11}{'storage':<11}policies / invariants")
        for result, outcome in rows:
            log(f"{str(result.call_id):<28}{result.decision:<9}{result.status:<11}{outcome:<11}"
                f"{','.join(result.policy_ids) or '-'} / {','.join(result.invariant_ids) or '-'}")

        actual = [[r.call_id, r.decision.value, o, list(r.policy_ids)] for r, o in rows]
        checks["decisions match the labelled samples"] = actual == expected
        checks["I1 unverified disclosure flagged"] = any("I1" in r.invariant_ids for r, _ in rows)
        checks["I2 post-opt-out solicitation flagged"] = any("I2" in r.invariant_ids for r, _ in rows)
        checks["I3 post-termination action flagged"] = any("I3" in r.invariant_ids for r, _ in rows)
        checks["I5/I10 rejected input never PASS"] = all(
            r.decision != "PASS" for r, _ in rows if r.status != "COMPLETED")
        first, again = ([engine.audit(i).deterministic() for i in iter_file(SAMPLES)] for _ in range(2))
        checks["I6 identical input, identical decision"] = first == again
        before = store.metrics()["total_audits"]
        run_batch(iter_file(SAMPLES), store=store, engine=engine)
        checks["I7 resubmission creates no new records"] = store.metrics()["total_audits"] == before
        _, stored = store.find(limit=500)
        dumped = json.dumps(stored)
        evidence = [f["evidence"] for r in stored for f in r["findings"]]
        checks["I8 no secrets or digits in stored evidence"] = (
            not any(s in dumped for s in SECRETS) and not any(re.search(r"\d", e) for e in evidence))
        checks["audit hash chain verifies"] = store.verify_chain()
        metrics = store.metrics()

    export = out_dir / "demo_results.jsonl"
    export.write_text("".join(r.model_dump_json() + "\n" for r, _ in rows),
                      encoding="utf-8")
    log("\nInvariant and integrity checks")
    for name, ok in checks.items():
        log(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    log(f"\nSubmissions: {counts.get('submitted', 0)}  stored audits: {metrics['total_audits']}  "
        f"decisions: {metrics['decisions']}  rejected: {metrics['rejected_inputs']}  "
        f"conflicts: {metrics['conflicts']}")
    log(f"Sanitised results: {export}")
    log(f"Elapsed: {time.perf_counter() - started:.2f} s (excludes installation)")
    return all(checks.values())
