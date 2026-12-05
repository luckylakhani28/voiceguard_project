# Test and verification report (3 December 2026)

Environment: Windows 11, AMD Ryzen 7 5800HS (16 logical CPUs), 16 GB, Python 3.12.10.
Final detector `1.0.0+1e2ec483f97a`, policy `1.0.0+e83f1bce`.

## Automated tests
`python -m pytest --cov`: **180 passed, 0 failed, 0 skipped**, 1 deprecation warning (Starlette test client),
**94%** total coverage. engine, temporal, normalize, policy, redact 100%; api and detect 97%; storage 94%;
ingest 91%; lowest contextual 82%; `__main__` 0% (exercised by the demo, not pytest).

| Directory | Scope |
|---|---|
| `tests/unit` | validation, strict JSON, normalisation, redaction, policy loading, state rules, metrics, leakage |
| `tests/integration` | demo, storage, concurrency, API, CLI, parallel batch, benchmark smoke, dashboard (AppTest) |
| `tests/property` | Hypothesis checks of I1-I6, I8-I10 and termination (derandomised) |
| `tests/adversarial` | obfuscation, negation, rhetorical requests, injection, long input, audit regressions |

History: 139 passed before the audit; Codex's one full run 167 passed / 2 failed; Codex's final tree 169 passed
when Claude ran it; 180 after the A19-A20 fixes and their regressions. One newly written test sentence was
replaced before commit: it was a reference-resolution gap (also present at `f0256d6`), not a negation case.

## Live checks after the fixes
| Check | Result |
|---|---|
| API, loopback, no API key | plain audit 200; events without or with wrong event key 401; right key 200; batch with events and no key 401 |
| API with `VOICEGUARD_API_KEY` | without header 401, with header 200 |
| Non-loopback client without key | 401 in the test client; not tried over a real network |
| Dashboard upload in the browser | file injected into the real upload control by script: valid file FAIL, invalid UTF-8 rejected; OS file dialog not used |
| Dashboard demo mode | no upload or text box, empty isolated database, built-in sample audits |
| `pip check` | no broken requirements |
| Frozen dataset checksum in a fresh clone | matches |
| CI workflow YAML | parses (never executed) |
| Code graph | regenerated: 483 nodes, 1,188 edges, 17 communities; no absolute paths |

## Evaluation
- 66 held-out cases: all figures identical before and after the audit fixes (`benchmarks/evaluation.json`).
- 64 independent cases: initial 53/64, regression 55/64; table in `README.md`. Leakage is checked only for the
  secrets listed in those cases. Nothing was tuned against the remaining nine differences.

## Performance
5,000 calls, three alternating runs, `f0256d6` vs `aadd5a7` (`benchmarks/ab_audit_fixes.json`): engine 452-467
vs 449-461 calls/s, persisted 416-424 vs 420-425, identical decision counts. Chain verification 0.04 s vs
0.5 s. The 100,000-call figures in `benchmarks/REPORT.md` are from the earlier detector and were not re-run.

## Three-minute requirement
| Path (Windows) | Time |
|---|---|
| `py -3.12 scripts/run_demo.py`, fresh clone of `aadd5a7`, no pip cache | **21 s** cold, 5.5 s second run |
| Full dev install then demo (measured before the audit; dependencies unchanged) | 197 s, **exceeds** three minutes |

## Fresh-clone verification (`6fd76d3`)
Full dev install, 180 passed, demo exit 0, `pip check` clean, regression evaluation reproduced (55/64). A separate
environment with only `requirements.txt` (as Streamlit Community Cloud would install) loaded the dashboard in demo
mode with no exception; this is not a hosted deployment.

## Not verified
- Docker build and run (Docker not installed). CI is configured to do it; **it has never run**.
- Linux, GitHub Actions, any hosted deployment.
- 100,000-call benchmark on the final detector; 1,000,000-call run.
- Human code review; compliance with the official problem brief (not supplied).
