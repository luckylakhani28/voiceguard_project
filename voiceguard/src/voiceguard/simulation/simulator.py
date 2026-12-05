"""Concurrent call simulator: many threads audit synthetic calls and write to the same store.

Auditing is CPU-bound pure Python, so threads interleave rather than run in parallel (GIL). The point
here is to exercise concurrent persistence and to feed the live monitor with real results.
Process-level parallelism is measured by the benchmark.
"""

import random
import threading
import time
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from ..generator import generate
from .live import new_id

MAX_CALLS = 20_000
MAX_CONCURRENCY = 32


class Simulator:
    def __init__(self, engine_provider, store):
        self.engine, self.store = engine_provider, store
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.stop_event = threading.Event()
        self.state: dict = {"running": False}
        self.feed: deque = deque(maxlen=50)
        self.in_flight: dict[str, str] = {}

    def start(self, calls: int, concurrency: int, violation_share: float = 0.2, agents: int = 5,
              delay_ms: int = 0, seed: int | None = None) -> dict:
        if not (1 <= calls <= MAX_CALLS and 1 <= concurrency <= MAX_CONCURRENCY and 0 <= violation_share <= 1
                and 1 <= agents <= 50 and 0 <= delay_ms <= 5000):
            raise ValueError("simulation parameters out of range")
        with self.lock:
            if self.state.get("running"):
                raise RuntimeError("a simulation is already running")
            seed = random.randrange(1000, 100_000) if seed is None else seed
            run_id = new_id("SIM")
            self.state = {"running": True, "run_id": run_id, "requested": calls, "completed": 0, "errors": 0,
                          "concurrency": concurrency, "seed": seed, "violation_share": violation_share,
                          "decisions": {}, "outcomes": {}, "policy_counts": {}, "seconds": 0.0,
                          "calls_per_second": None}
            self.stop_event.clear()
            self.feed.clear()
            self.thread = threading.Thread(
                target=self._run, args=(run_id, calls, concurrency, violation_share, agents, delay_ms, seed),
                daemon=True)
            self.thread.start()
        return self.status()

    def _one(self, run_id: str, n: int, payload: dict, agents: int, delay_ms: int):
        payload = {**payload, "call_id": f"{run_id}-{n:05d}", "agent_id": f"agent-{n % agents + 1:02d}"}
        with self.lock:
            self.in_flight[payload["call_id"]] = payload["agent_id"]
        try:
            if delay_ms:
                time.sleep(delay_ms / 1000)  # stands in for call duration
            result = self.engine().audit(payload)
            return result, self.store.save(result, "simulation")
        finally:
            with self.lock:
                self.in_flight.pop(payload["call_id"], None)

    def _run(self, run_id, calls, concurrency, share, agents, delay_ms, seed):
        started = time.perf_counter()
        decisions, outcomes, policies = Counter(), Counter(), Counter()
        completed = errors = 0
        source = enumerate(p for _, _, p in generate(calls, seed=seed, violation_share=share))
        try:
            with ThreadPoolExecutor(concurrency) as pool:
                pending: set = set()
                while True:
                    while len(pending) < concurrency * 2 and not self.stop_event.is_set():
                        item = next(source, None)
                        if item is None:
                            break
                        pending.add(pool.submit(self._one, run_id, *item, agents, delay_ms))
                    if not pending:
                        break
                    done, pending = wait(pending, return_when=FIRST_COMPLETED)
                    for future in done:
                        try:
                            result, outcome = future.result()
                        except Exception:  # counted and shown, never swallowed silently
                            errors += 1
                            continue
                        completed += 1
                        decisions[result.decision.value] += 1
                        outcomes[outcome] += 1
                        policies.update(result.policy_ids)
                        errors += result.status != "COMPLETED"
                        with self.lock:
                            self.feed.appendleft({
                                "call_id": result.call_id, "agent_id": result.agent_id, "status": result.status,
                                "decision": result.decision, "risk_level": result.risk_level,
                                "policy_ids": result.policy_ids, "audited_at": result.ops.audited_at,
                                "audit_id": result.audit_id})
                    elapsed = time.perf_counter() - started
                    with self.lock:
                        self.state.update(completed=completed, errors=errors, decisions=dict(decisions),
                                          outcomes=dict(outcomes), policy_counts=dict(policies),
                                          seconds=round(elapsed, 3),
                                          calls_per_second=round(completed / elapsed, 1))
        finally:
            with self.lock:
                self.state["running"] = False

    def stop(self) -> dict:
        self.stop_event.set()
        return self.status()

    def join(self, timeout: float | None = None):
        if self.thread:
            self.thread.join(timeout)

    def status(self) -> dict:
        with self.lock:
            return {**self.state, "feed": list(self.feed),
                    "in_flight": [{"call_id": c, "agent_id": a} for c, a in list(self.in_flight.items())[:32]]}
