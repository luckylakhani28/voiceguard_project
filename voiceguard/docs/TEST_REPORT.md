# Test report (6 December 2026)

Linux, 2 logical CPUs. All runs executed; nothing here is assumed.

| Check | Result |
|---|---|
| `pytest`, Python 3.13.18 | 250 passed  |
| `pytest`, Python 3.12.13 | 250 passed  |
| Line+branch coverage | 92% |
| `voiceguard demo` | 9/9 checks PASS |
| `scripts/start.py` from a clean copy, Python 3.12 | served UI and API; GET routes returned 200 |
| Persistence across restart | record found |
| Browser run (Chromium) of all 8 pages | simulation, gate, notes, settings, downloads, lab, search, chain check; no console errors; no horizontal overflow at 390 px |
| Adversarial lab, seed 1 | 125/125 (first run 123/125: spaced Aadhaar/card digits missed, then fixed) |
| Docker image build | **not verified**: registry blocked in the build environment |
| GitHub Actions | **not run** |

## Invariants (`tests/invariants/`)
S1 redaction before persistence · S2 consent gate · S3 escalation · S4 critical flagged · S5 audit record ·
S6 idempotence · S7 concurrency · S8 reproducibility · S9 invalid input · S10 isolation.
These are tests over chosen adversarial inputs, not proofs over all inputs. S1–S4 hold only for text the
detectors recognise.

Writing them exposed two bugs, both fixed: a greeting let "Hello, your instalment is due" pass the consent
gate; "I don't want to speak to a manager" counted as an escalation request.

## Accuracy (inherited P001–P008 scope)
| Set | 1.0 documented | 2.0 measured |
|---|---|---|
| 66 held-out, flagged F1 | 0.93 | 0.93 |
| 64 independent: exact / false pass / false flag | 55 / 2 / 4 | 55 / 2 / 4 |

Regression runs, not unseen accuracy. New policies P009–P014 have no independent set.

## Test changes to inherited files
Policy count 8 → 14; one monkeypatched function accepts the new argument; the dashboard test was removed
with the dashboard.
