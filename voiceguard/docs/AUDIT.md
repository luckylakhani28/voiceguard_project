# Phase 1: audit of VoiceGuard 1.0 as received

**Stack:** Python ≥3.12, Pydantic, PyYAML, FastAPI, Uvicorn, Streamlit, SQLite. Pinned with `uv`.
**Layout:** `src/voiceguard` (14 modules), one 1,360-line `dashboard/app.py`, `configs/policies.yaml` (P001–P008).
**API:** `/health /ready /audit /audit/batch /audits /audits/{id} /metrics /policies`.
**Database:** `audits` (hash-chained), `audit_policies`, `incidents`.
**Tests:** unit, integration, property, adversarial; all passed here on Python 3.13 before any change.
**Deployment:** Dockerfile (demo command), GitHub Actions, Streamlit Community Cloud link.

## Working
Temporal verification, negation handling, de-obfuscation, redacted evidence, idempotent storage, CLI, API,
dashboard, batch workers, benchmarks, evaluation.

## Gaps found (probed before changing code)
| Probe | 1.0 result |
|---|---|
| Customer asks for a human, agent starts selling | PASS |
| Customer refuses recording, agent continues | PASS |
| "Take a new loan to repay this one" | PASS |
| Agent reads out Aadhaar and PAN | PASS |
| `redact("PAN ABCDE1234F")` | `PAN ABCDE[REDACTED]F` |

Also missing: preventive gate, agent identity, risk level, investigation workflow, configuration, report
export from the UI, simulator, adversarial lab.

## Weaknesses
- Architecture: single large UI file; no way to stop a call; policy changes needed a file edit.
- Security: no cross-origin or Host check on the keyless loopback API; framework 422 responses would echo
  input on typed routes; identifiers could hold personal data.
- Performance: chain verification quadratic (no index on `audit_policies.seq`).
- Documentation: README recorded Docker and Linux as unverified.

## What was removed
The Streamlit dashboard and its test (replaced by `web/`, which drops a large dependency tree), the
Streamlit demo mode with it, generated code graphs, and dev-container config. The 1.0 documents are kept in
`docs/inherited/`. The old hosted Streamlit link serves 1.0, not this project.
