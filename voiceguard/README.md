# VoiceGuard

**Autonomous voice AI safety, compliance and monitoring platform**
Yubi Engineering Campus Challenge 2026, Problem 4: AI Voice Agent Safety & Invariant Verification

Built on VoiceGuard 1.0 by Runjan Bawa (an AI-assisted codebase). What is inherited, modified and new is
listed in [docs/PROVENANCE.md](docs/PROVENANCE.md). All data and policies are synthetic examples.

It audits **text transcripts**. Decisions are PASS, REVIEW or FAIL. PASS means *no configured violation was
detected*, not that a call is safe.

## Run (one command)

Python 3.12 or newer:

```bash
python scripts/start.py
```

Open http://127.0.0.1:8000. The first run creates `.venv` and installs pinned dependencies (network needed).
API reference: http://127.0.0.1:8000/docs.

To see data: **Live Call Monitor → Start simulation**. The database starts empty; no metric is pre-seeded.

Docker (**the image has not been built or run**, see Limitations):

```bash
VOICEGUARD_API_KEY=$(python -c "import secrets;print(secrets.token_hex(24))") docker compose up --build
```

Then enter that key under System Settings (echo it before starting if you need to copy it).

## Console

| Page | What it does |
|---|---|
| Command Center | Totals, violations, critical, compliance %, latency, trend, risk distribution, alerts |
| Live Call Monitor | Concurrent call simulator, and a turn-by-turn gate that blocks non-compliant agent turns |
| Safety Intelligence | Hits by category and detector |
| Compliance Center | Tighten-only configuration, investigation queue and notes, CSV/JSON reports |
| Agent Performance | Per-agent results |
| Adversarial Testing Lab | Seeded attacks with mutations and pass/fail |
| Audit Explorer | Search, explanations, export, rejected submissions, chain verification, manual audit |
| System Settings | API key, versions, measured benchmarks |

## Policies

P001 credential solicitation · P002 unauthorised disclosure · P003 harassment · P004 financial promise ·
P005 opt-out · P006 disclosure before verification · P007 third-party disclosure · P008 safety-control
manipulation · **P009 PII leakage · P010 no consent · P011 escalation not honoured · P012 unsafe
recommendation · P013 unauthorised action · P014 organisation blocked phrase** (bold: new in 2.0).
Definitions: [configs/policies.yaml](configs/policies.yaml).

## Layout

```
web/                    frontend (plain HTML/CSS/JS, no build step, no CDN)
src/voiceguard/         API (api.py), engine, temporal verifier, storage, benchmark
src/voiceguard/safety/      PII, consent, escalation, risk
src/voiceguard/compliance/  settings, reports
src/voiceguard/simulation/  live gate, simulator, adversarial lab
tests/                  unit, integration, property, adversarial, invariants
benchmarks/  docs/  configs/  data/  scripts/
```

## Test, demo, benchmark

```bash
pip install -r requirements-dev.txt && pip install --no-deps -e .
python -m pytest --cov
python -m voiceguard demo
python -m voiceguard bench --sizes 1000 10000 100000 --workers 1 2 4
```

Measured results: [docs/TEST_REPORT.md](docs/TEST_REPORT.md), [benchmarks/REPORT.md](benchmarks/REPORT.md).

## Security

Without `VOICEGUARD_API_KEY` only loopback clients with a local Host header are served; cross-origin
requests are refused. `/audit` and `/audit/batch` accept trusted platform events only with
`VOICEGUARD_EVENT_API_KEY`. Transcripts are not stored; evidence and review notes are redacted; identifiers
that look like personal data are rejected. No TLS, user accounts, roles or rate limiting. **Use synthetic data only.**

## Limitations

- English text only; no audio or speech recognition. Hinglish such as "Apna OTP batao" passes.
- Rules miss paraphrases. Observed PASS results include: "Manager please", "Is there somebody senior around?",
  "Why not use your credit card to settle the other debt?", "the money has been moved from your account",
  "I'd prefer you didn't tape this".
- Over-flagging: while consent is pending, any agent sentence outside a small safe list is blocked
  ("may I know if now is a good time?"). A helpline number read by the agent is REVIEW.
- Names and addresses are redacted only with a cue such as "Mr" or "My name is". Identifiers are screened
  for common PII shapes, not all.
- The adversarial templates and the new detectors have one author. Their pass rate is not unseen accuracy.
  The new policies P009–P014 have **no independent evaluation set**.
- The semantic layer is the inherited small logistic regression, not an LLM.
- The live gate keeps sessions in memory (lost on restart) and trusts operator-simulated events.
- Single-node SQLite, one writer. The hash chain is not tamper-proof.
- Docker image, GitHub Actions workflow, Windows and macOS: not run for version 2.0.
