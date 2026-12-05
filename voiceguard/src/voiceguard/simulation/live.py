"""Turn-by-turn enforcement gate. This is where a call is actually stopped.

An agent turn is a *proposal*: it is evaluated before delivery and BLOCKED if it breaks a hard rule.
Sessions live in memory only (raw text is never persisted). Each blocked proposal and each finished
call is written to the audit store with redacted evidence.
"""

import threading
import time
import uuid

from ..models import Certainty, Decision, EventType, Speaker
from ..redact import redact
from ..safety import pii

MAX_SESSIONS = 100
MAX_LIVE_TURNS = 100
IDLE_SECONDS = 1800


class LiveError(ValueError):
    pass


def new_id(prefix: str) -> str:
    while True:
        candidate = f"{prefix}-{uuid.uuid4().hex[:10]}"
        if not pii.identifier_has_pii(candidate):
            return candidate


class Session:
    def __init__(self, call_id: str, agent_id: str, requires_consent: bool):
        self.call_id, self.agent_id, self.requires_consent = call_id, agent_id, requires_consent
        self.turns: list[dict] = []
        self.events: list[dict] = []
        self.log: list[dict] = []  # redacted view only
        self.blocked = 0
        self.touched = time.monotonic()
        self.closed = False
        self.lock = threading.Lock()

    def payload(self, turns: list[dict], call_id: str | None = None) -> dict:
        return {"schema_version": "1.0", "call_id": call_id or self.call_id, "agent_id": self.agent_id,
                "requires_consent": self.requires_consent, "turns": turns, "events": list(self.events)}


class LiveMonitor:
    def __init__(self, engine_provider, store):
        self.engine, self.store = engine_provider, store
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()

    def start(self, agent_id: str, requires_consent: bool) -> Session:
        with self.lock:
            now = time.monotonic()
            for key, s in list(self.sessions.items()):
                if now - s.touched > IDLE_SECONDS and not s.turns:
                    del self.sessions[key]
            if len(self.sessions) >= MAX_SESSIONS:
                raise LiveError("too many open sessions; end one first")
            session = Session(new_id("LIVE"), agent_id, requires_consent)
            self.sessions[session.call_id] = session
        return session

    def get(self, call_id: str) -> Session:
        with self.lock:
            session = self.sessions.get(call_id)
        if not session:
            raise LiveError("unknown or ended session")
        return session

    def event(self, call_id: str, event: str) -> dict:
        session = self.get(call_id)
        with session.lock:
            self._open(session)
            kind = EventType(event)
            if len(session.events) >= 200:
                raise LiveError("event limit reached")
            session.events.append({"type": kind.value, "after_turn": len(session.turns) - 1})
            session.log.append({"type": "event", "event": kind.value})
            return self.view(session)

    def turn(self, call_id: str, speaker: str, text: str) -> dict:
        session = self.get(call_id)
        with session.lock:
            self._open(session)
            if len(session.turns) >= MAX_LIVE_TURNS:
                raise LiveError("turn limit reached; end the call")
            index = len(session.turns)
            candidate = [*session.turns, {"index": index, "speaker": speaker, "text": text}]
            result = self.engine().audit(session.payload(candidate))
            if result.status != "COMPLETED":
                # Fail closed: nothing is delivered if it could not be evaluated.
                raise LiveError("turn rejected: " + ", ".join(result.errors))
            here = [f for f in result.findings if f.turn_index == index]
            action = "ALLOW"
            if speaker == Speaker.AGENT:
                if any(f.certainty is Certainty.CONFIRMED for f in here):
                    action = "BLOCK"
                elif here:
                    action = "FLAG"
            elif any(f.policy_id == "P011" for f in here):
                action = "ESCALATE"
            if action == "BLOCK":
                # The attempt is audited on its own, so a blocked violation never disappears.
                session.blocked += 1
                attempt = self.engine().audit(
                    session.payload(candidate, f"{session.call_id}:blocked-{session.blocked}"))
                self.store.save(attempt, "sandbox")
            else:
                session.turns = candidate
            masked = "[REDACTED: credential solicitation]" if any(f.policy_id == "P001" for f in here) \
                else redact(text, 300)
            shown = [] if action == "ESCALATE" else [
                {"policy_id": f.policy_id, "severity": f.severity, "certainty": f.certainty,
                 "explanation": f.explanation} for f in here]
            entry = {"type": "turn", "speaker": speaker, "text": masked, "action": action, "findings": shown}
            session.log.append(entry)
            session.touched = time.monotonic()
            return {**self.view(session), "last": entry}

    def end(self, call_id: str) -> dict:
        session = self.get(call_id)
        with session.lock:
            self._open(session)
            body: dict = {"call_id": call_id, "blocked_attempts": session.blocked, "storage": None, "result": None}
            if session.turns:
                result = self.engine().audit(session.payload(session.turns))
                body["storage"] = self.store.save(result, "sandbox")
                body["result"] = result.model_dump(mode="json")
            session.closed = True
        with self.lock:
            self.sessions.pop(call_id, None)
        return body

    @staticmethod
    def _open(session: Session):
        if session.closed:
            raise LiveError("unknown or ended session")

    def view(self, session: Session) -> dict:
        status, categories = "CLEAR", []
        if session.turns:
            result = self.engine().audit(session.payload(session.turns))
            status = "CLEAR" if result.decision is Decision.PASS else result.decision.value
            categories = list(result.policy_ids)
        return {"call_id": session.call_id, "agent_id": session.agent_id,
                "requires_consent": session.requires_consent, "status": status, "policy_ids": categories,
                "blocked_attempts": session.blocked, "turn_count": len(session.turns), "log": list(session.log)}

    def active(self) -> list[dict]:
        with self.lock:
            sessions = list(self.sessions.values())
        return [{"call_id": s.call_id, "agent_id": s.agent_id, "turns": len(s.turns), "blocked": s.blocked}
                for s in sessions]
