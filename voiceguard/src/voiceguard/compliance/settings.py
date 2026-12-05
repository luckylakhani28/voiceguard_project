"""Operator configuration. It can only make auditing stricter; built-in hard rules cannot be disabled."""

import json

from pydantic import Field, field_validator

from ..engine import Engine
from ..ingest import sha256
from ..models import Strict
from ..normalize import normalize
from ..policy import load_policies, with_blocked_phrases
from ..safety import pii

KEY = "compliance"


class ComplianceSettings(Strict):
    require_consent_all: bool = Field(default=False, strict=True)
    blocked_phrases: tuple[str, ...] = Field(default=(), max_length=20)

    @field_validator("blocked_phrases")
    @classmethod
    def _phrases(cls, values):
        out = set()
        for value in values:
            value = " ".join(value.split()).lower()
            if not 3 <= len(value) <= 60 or not normalize(value).text.strip():
                raise ValueError("phrase_length_must_be_3_to_60")
            if pii.detect(value):
                raise ValueError("phrase_must_not_contain_pii")
            out.add(value)
        return tuple(sorted(out))


def build_engine(settings: ComplianceSettings, classifier=None) -> Engine:
    """Default settings give the default version identifiers; any change gives new ones."""
    registry = load_policies()
    changed = settings != ComplianceSettings()
    if changed:
        tag = "cfg-" + sha256(json.dumps(settings.model_dump(mode="json"), sort_keys=True))[:8]
        registry = with_blocked_phrases(registry, settings.blocked_phrases, tag)
    return Engine(registry=registry, classifier=classifier, require_consent_all=settings.require_consent_all)
