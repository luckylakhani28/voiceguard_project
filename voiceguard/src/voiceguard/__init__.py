"""VoiceGuard: safety auditing for AI voice agent conversations."""

import os
from pathlib import Path

__version__ = "2.0.0"

# Repository root holding configs/ and data/. Override with VOICEGUARD_HOME when installed elsewhere.
HOME = Path(os.environ.get("VOICEGUARD_HOME") or Path(__file__).resolve().parents[2])
