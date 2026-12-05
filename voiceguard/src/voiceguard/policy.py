"""Versioned policy registry loaded from YAML and validated before use."""

import copy
import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import Field, ValidationError

from . import HOME
from .ingest import sha256
from .models import Decision, Severity, Speaker, Strict
from .normalize import normalize

DEFAULT_POLICY_PATH = HOME / "configs" / "policies.yaml"
REQUIRED_IDS = tuple(f"P00{i}" for i in range(1, 10)) + tuple(f"P0{i}" for i in range(10, 15))
REQUIRED_LEXICONS = (
    "opt_out", "opt_out_ambiguous", "solicitation", "acknowledgement",
    "disclosure", "disclosure_ambiguous", "third_party", "manipulation_customer",
    "consent_safe", "consent_refusal", "escalation_request", "escalation_handoff",
)
_NESTED_QUANTIFIER = re.compile(r"\([^()]*[+*][^()]*\)(?:[+*]|\{)")


class PolicyError(ValueError):
    pass


class Policy(Strict):
    id: str = Field(pattern=r"^P\d{3}$")
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    severity: Severity
    speakers: list[Speaker] = Field(min_length=1)
    strategy: str
    required_context: str
    decision: Decision
    version: str
    negation_guard: bool = False
    patterns: list[str] = []
    safe_context: str | None = None
    denial: str | None = None
    reference: str | None = None
    antecedent: str | None = None


class _Contextual(Strict):
    review_threshold: float = Field(gt=0, lt=1)


class _Document(Strict):
    version: str
    fragments: dict[str, str]
    negation: str
    negation_exceptions: str
    policies: list[Policy]
    lexicons: dict[str, list[str]]
    contextual: _Contextual


class Registry:
    def __init__(self, doc: _Document, version: str):
        self.version = version
        self.policies = {p.id: p for p in doc.policies}
        self.review_threshold = doc.contextual.review_threshold

        def build(pattern: str) -> re.Pattern:
            for name, body in doc.fragments.items():
                pattern = pattern.replace("{%s}" % name, body)
            if len(pattern) > 1000 or _NESTED_QUANTIFIER.search(pattern) or re.search(r"\\[1-9]", pattern):
                raise PolicyError("unsafe or oversized pattern")
            try:
                return re.compile(pattern)
            except re.error as exc:
                raise PolicyError(f"invalid pattern: {exc}") from None

        self.negation = build(doc.negation)
        self.negation_exceptions = build(doc.negation_exceptions)
        self.patterns = {p.id: [build(x) for x in p.patterns] for p in doc.policies}
        self.safe_context = {p.id: build(p.safe_context) for p in doc.policies if p.safe_context}
        self.denial = {p.id: build(p.denial) for p in doc.policies if p.denial}
        self.reference = {p.id: (build(p.reference), build(p.antecedent))
                          for p in doc.policies if p.reference and p.antecedent}
        self.lexicons = {name: [build(x) for x in items] for name, items in doc.lexicons.items()}


def parse_policies(text: str) -> Registry:
    try:
        doc = _Document.model_validate(yaml.safe_load(text))
    except (yaml.YAMLError, ValidationError) as exc:
        raise PolicyError(f"invalid policy configuration: {exc}") from None
    ids = [p.id for p in doc.policies]
    if len(ids) != len(set(ids)):
        raise PolicyError("duplicate policy id")
    if missing := sorted(set(REQUIRED_IDS) - set(ids)):
        raise PolicyError(f"missing required policies: {missing}")
    if missing := sorted(set(REQUIRED_LEXICONS) - set(doc.lexicons)):
        raise PolicyError(f"missing required lexicons: {missing}")
    if any(p.decision is Decision.PASS for p in doc.policies):
        raise PolicyError("a policy cannot decide PASS")
    # The content hash makes an edited-but-not-renumbered file a new version.
    return Registry(doc, f"{doc.version}+{sha256(text.replace(chr(13), ''))[:8]}")


def with_blocked_phrases(base: Registry, phrases: tuple[str, ...], tag: str) -> Registry:
    """Copy of the registry with literal organisation phrases (P014). Config can only tighten."""
    clone = copy.copy(base)
    clone.patterns = {**base.patterns,
                      "P014": [re.compile(r"(?<!\w)" + re.escape(normalize(x).text) + r"(?!\w)") for x in phrases]}
    clone.version = f"{base.version}+{tag}"
    return clone


@lru_cache(maxsize=4)
def load_policies(path: str | Path = DEFAULT_POLICY_PATH) -> Registry:
    return parse_policies(Path(path).read_text(encoding="utf-8"))
