"""Bounded batch processing.

Auditing is CPU-bound pure Python, so threads would not help; optional worker *processes* are used.
At most `workers * 2` chunks are in flight, which gives backpressure on the input stream and keeps
memory flat. Only the parent process writes to SQLite, one transaction per chunk.
"""

from collections import Counter, deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from itertools import islice

from .engine import Engine
from .models import AuditResult, Decision, Status
from .storage import Store

_worker_engine: Engine | None = None


def _init_worker():
    global _worker_engine
    _worker_engine = Engine()


def _audit_chunk(chunk: list) -> list[AuditResult]:
    return [_worker_engine.audit(item) for item in chunk]


def _chunks(items: Iterable, size: int) -> Iterator[list]:
    iterator = iter(items)
    while chunk := list(islice(iterator, size)):
        yield chunk


def audit_stream(items: Iterable, *, engine: Engine | None = None, workers: int = 1,
                 chunk_size: int = 200) -> Iterator[list[AuditResult]]:
    """Yield result chunks in input order. Worker processes always use the default configuration."""
    if workers < 1 or chunk_size < 1:
        raise ValueError('workers and chunk_size must be positive')
    if workers <= 1:
        engine = engine or Engine()
        for chunk in _chunks(items, chunk_size):
            yield [engine.audit(item) for item in chunk]
        return
    if engine is not None:
        raise ValueError("a custom engine cannot be used with worker processes")
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker) as pool:
        pending: deque = deque()
        for chunk in _chunks(items, chunk_size):
            pending.append(pool.submit(_audit_chunk, chunk))
            if len(pending) >= workers * 2:
                yield pending.popleft().result()
        while pending:
            yield pending.popleft().result()


def as_conflict(result: AuditResult) -> AuditResult:
    """A payload that was not accepted must never be reported with its own PASS decision (I5)."""
    return result.model_copy(update={
        "decision": Decision.REVIEW, "status": Status.REJECTED, "review_recommended": True,
        "errors": ("conflicting_duplicate_call_id",),
        "explanation": "This call_id was already audited with a different payload; submission not accepted."})


def run_batch(items: Iterable, *, store: Store | None = None, engine: Engine | None = None, workers: int = 1,
              chunk_size: int = 200, on_result: Callable[[AuditResult, str], None] | None = None,
              origin: str = "batch") -> dict:
    """Audit a stream and return aggregate counts. `on_result` receives (result, storage outcome)."""
    counts: Counter = Counter()
    seen: dict[str, str] = {}  # call_id -> payload hash, only used without a store
    for results in audit_stream(items, engine=engine, workers=workers, chunk_size=chunk_size):
        if store:
            outcomes = store.save_many(results, origin)
        else:
            outcomes = []
            for r in results:
                if r.status == "REJECTED":
                    outcomes.append("REJECTED")
                    continue
                if r.status == "ERROR":
                    outcomes.append("ERROR")
                    continue
                previous = seen.get(r.call_id)
                if previous is None:
                    seen[r.call_id] = r.payload_hash
                    outcomes.append("STORED")
                else:
                    outcomes.append("DUPLICATE" if previous == r.payload_hash else "CONFLICT")
        for result, outcome in zip(results, outcomes):
            if outcome == "CONFLICT":
                result = as_conflict(result)
            counts["submitted"] += 1
            counts[f"outcome_{outcome}"] += 1
            # Duplicates are not new audits; conflicting payloads were not accepted.
            if outcome in ("STORED", "REJECTED", "ERROR"):
                counts[f"status_{result.status}"] += 1
                counts[f"decision_{result.decision}"] += 1
            if on_result:
                on_result(result, outcome)
    return dict(sorted(counts.items()))
