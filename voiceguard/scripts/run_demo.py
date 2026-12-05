"""One command from a clean checkout to a finished demonstration: py -3.12 scripts/run_demo.py

Creates .venv-demo, installs only the pinned core dependencies and runs `python -m voiceguard demo`.
"""

import os
import subprocess
import sys
import time
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    if sys.version_info < (3, 12):
        print("Python 3.12 or newer is required.", file=sys.stderr)
        return 2
    started = time.perf_counter()
    env_dir = ROOT / ".venv-demo"
    python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        venv.create(env_dir, with_pip=True)
    subprocess.run([str(python), "-m", "pip", "install", "-q", "--disable-pip-version-check",
                    "-r", str(ROOT / "requirements-core.txt")], check=True)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1"}
    code = subprocess.run([str(python), "-m", "voiceguard", "demo"], cwd=ROOT, env=env).returncode
    print(f"Total including environment setup: {time.perf_counter() - started:.1f} s")
    return code


if __name__ == "__main__":
    sys.exit(main())
