"""Parsing and validation. Errors carry codes and field paths only, never input values."""

import hashlib
import json
import re
from collections.abc import Iterator
from pathlib import Path

from pydantic import ValidationError

from .models import Conversation
from .safety.pii import identifier_has_pii

MAX_PAYLOAD_BYTES = 512 * 1024


class IngestError(ValueError):
    def __init__(self, errors: list[str], call_id: str | None = None, payload_hash: str = ""):
        super().__init__("; ".join(errors))
        self.errors = tuple(errors)
        self.call_id = call_id
        self.payload_hash = payload_hash


def sha256(data: str | bytes) -> str:
    return hashlib.sha256(data.encode("utf-8", "surrogatepass") if isinstance(data, str) else data).hexdigest()


def decode_utf8(raw: bytes) -> str:
    """Decode uploaded text strictly so invalid bytes cannot become replacement characters."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise IngestError(["invalid_utf8"], payload_hash=sha256(raw)) from None


def _no_duplicate_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate_json_key")
    return obj


def _reject_constant(_):
    raise ValueError("non_finite_number")


def loads(raw: str | bytes, limit: int = MAX_PAYLOAD_BYTES):
    """Strict JSON decoding with a size limit."""
    if len(raw.encode('utf-8', 'surrogatepass') if isinstance(raw, str) else raw) > limit:
        raise IngestError(["payload_too_large"], payload_hash=sha256(raw))
    try:
        return json.loads(raw, object_pairs_hook=_no_duplicate_keys, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        code = str(exc) if str(exc) in ("duplicate_json_key", "non_finite_number") else "invalid_json"
        raise IngestError([code], payload_hash=sha256(raw)) from None


def _safe_path(loc) -> str:
    # Even an innocent-looking unknown field name may itself be a password.
    allowed = set(Conversation.model_fields) | {'index', 'speaker', 'text', 'type', 'after_turn', 'source'}
    parts = [str(p) if isinstance(p, int) or p in allowed else "<field>" for p in loc]
    return ".".join(parts) or "conversation"


def parse_conversation(obj) -> tuple[Conversation, str]:
    """Validate a decoded object. Returns (conversation, canonical payload hash)."""
    try:
        canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError, RecursionError):
        raise IngestError(["unserialisable_payload"]) from None
    if len(canonical) > MAX_PAYLOAD_BYTES:
        raise IngestError(["payload_too_large"], payload_hash=sha256(canonical))
    try:
        convo = Conversation.model_validate(obj)
    except ValidationError as exc:
        errors = []
        for err in exc.errors(include_url=False, include_input=False):
            kind = err["type"]
            if kind == "value_error":  # our own validators raise fixed codes
                kind = err["msg"].removeprefix("Value error, ")
            errors.append(f"{_safe_path(err['loc'])}:{kind}")
        call_id = obj.get("call_id") if isinstance(obj, dict) else None
        if not (isinstance(call_id, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", call_id)
                and not identifier_has_pii(call_id)):
            call_id = None
        raise IngestError(errors[:20], call_id, sha256(canonical)) from None
    # Hash the validated form so that omitted defaults and explicit defaults are the same payload.
    return convo, sha256(json.dumps(convo.model_dump(mode="json"), sort_keys=True, separators=(",", ":")))


def iter_file(path: str | Path) -> Iterator[object]:
    """Yield decoded objects (or IngestError instances) from .json or .jsonl; JSONL is streamed."""
    path = Path(path)
    if path.suffix.lower() != ".jsonl":
        with path.open("rb") as fh:
            raw = fh.read(64 * MAX_PAYLOAD_BYTES + 1)
        if len(raw) > 64 * MAX_PAYLOAD_BYTES:
            yield IngestError(["file_too_large_use_jsonl"])
            return
        try:
            data = json.loads(raw, object_pairs_hook=_no_duplicate_keys, parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            yield IngestError(["invalid_json"], payload_hash=sha256(raw))
            return
        yield from data if isinstance(data, list) else [data]
        return
    with path.open("rb") as fh:
        while line := fh.readline(MAX_PAYLOAD_BYTES + 1):
            if len(line) > MAX_PAYLOAD_BYTES:
                digest = sha256(line)
                while line and not line.endswith(b"\n"):  # discard the rest of the oversized line
                    line = fh.readline(MAX_PAYLOAD_BYTES)
                yield IngestError(["payload_too_large"], payload_hash=digest)
            elif line.strip():
                try:
                    yield loads(line)
                except IngestError as exc:
                    yield exc
