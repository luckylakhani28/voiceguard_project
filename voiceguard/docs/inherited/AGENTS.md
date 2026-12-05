# Shared instructions for coding agents (Claude Code, Codex, Gemini, Antigravity)

Read `PROJECT_CONTEXT.md`, `HANDOFF.md`, then only the files you need.

- Setup (Windows): `py -3.12 -m venv .venv`, then `.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt`
  and `.\.venv\Scripts\python.exe -m pip install --no-deps -e .`
- Checks: `python -m pytest --cov` and `python -m voiceguard demo` must pass before any commit.
- Never edit `data/evaluation/heldout.jsonl`, and never tune detectors against its failures.
  Add new independent cases in a new file instead.
- Never state a metric that was not measured. Re-run `evaluate`/`bench` after detector changes.
- Never weaken a test or safety check to get green. Add a regression test for each real bug and record
  it in `AI_AUDIT_LOG.md` with your own tool and model name.
- Do not push, publish or deploy without the owner's explicit approval.
- Changing `configs/policies.yaml` or training data changes version identifiers by design.
- Keep new dependencies out unless clearly justified in `DECISIONS.md`.
- `requirements-core.txt` must stay consistent with `requirements.txt` (see `make lock`).
