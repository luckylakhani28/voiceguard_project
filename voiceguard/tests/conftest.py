import pytest

from voiceguard.engine import Engine
from voiceguard.generator import compact_to_payload


@pytest.fixture(scope="session")
def engine():
    return Engine()


@pytest.fixture(scope="session")
def audit(engine):
    """audit([("A", "text"), ("C", "text")], events=[...]) -> AuditResult."""

    def run(turns, events=(), call_id="t-1"):
        events = None if events is None else list(events)
        return engine.audit(compact_to_payload(call_id, turns, events))

    return run
