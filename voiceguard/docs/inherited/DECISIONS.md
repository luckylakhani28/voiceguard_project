# Engineering decisions

| # | Decision | Reason | Cost accepted |
|---|---|---|---|
| D1 | Modular monolith | One process is enough for ~1.16 calls/s average; easy to defend | Horizontal scale needs a queue later |
| D2 | Trusted events separate from transcript | Speech cannot prove verification | Integrator must supply events |
| D3 | `events: null` differs from `[]` | Unknown telemetry is REVIEW; "nothing happened" is a violation | Integrators must be precise |
| D4 | Text signals only tighten state | False positives are reviewable; a spoofed loosening is not | Some over-flagging |
| D5 | Own logistic regression (stdlib) instead of scikit-learn or a transformer | Reproducible, no heavy dependency, small data | Weak generalisation |
| D6 | Model hits cause REVIEW only | Tiny synthetic training set; scores uncalibrated | Lower strict-view recall from the model |
| D7 | Policies and lexicons in YAML, version includes content hash | Auditable changes | Regex expertise needed |
| D8 | SQLite WAL, connection per operation, batched writes | Zero setup, transactional | Single writer |
| D9 | Sequential default, optional processes | CPU-bound under the GIL; see benchmark worker table | Per-worker model training at start |
| D10 | Hand-written regex rules guarded at load time | Predictable runtime | Guard is heuristic, not a proof against backtracking |
| D11 | Store agent-turn snippets only, redacted | Customer speech holds most secrets | Reviewers see less context |
| D12 | uv universal lock in `requirements.txt` | One pinned file for Windows, Linux, Docker, hosting | Includes dashboard deps in all installs; no hashes |
| D14 | ASCII fast path in normalisation | Profiling showed per-character Unicode work dominating | A second code path, kept equal by a property test |
| D15 | Separate core lockfile and `scripts/run_demo.py` | Full install took 197 s from cold; the demo needs two direct dependencies | Two lockfiles to keep in step |
| D13 | Held-out file committed before detector code | Prevents editing cases to fit | Same author wrote both, so not blind |
| D16 | Separate event key from the API key | Reading audits must not grant the power to assert verification | Two shared secrets; not a per-event signature |
| D17 | Withhold all evidence for credential requests | Secret values have no reliable boundary | Reviewers must consult the source system |
| D18 | Warning-vocabulary pattern between negation and match | Unknown words default to "not negated" | Unlisted warning phrasings are flagged |
