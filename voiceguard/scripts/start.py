"""One command: create a virtual environment, install pinned dependencies and serve the console.

    python scripts/start.py            # http://127.0.0.1:8000
"""

import argparse
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".venv"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if sys.version_info < (3, 12):
        print("Python 3.12 or newer is required.", file=sys.stderr)
        return 2
    python = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        venv.create(ENV, with_pip=True)
    subprocess.check_call([str(python), "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")])
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    print(f"VoiceGuard console: http://127.0.0.1:{args.port}  (Ctrl+C to stop)", flush=True)
    try:
        return subprocess.call([str(python), "-m", "voiceguard", "serve", "--port", str(args.port)],
                               cwd=ROOT, env=environment)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
