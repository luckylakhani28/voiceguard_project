# Handoff

## State
The Codex audit and Claude's final verification are committed locally on `main`. Nothing is pushed or deployed.
Code fixes: `aadd5a7`. Frozen independent evidence: `6db88a6`. Tests: 180 passed, 94% coverage.

## Do not change
- `data/evaluation/heldout.jsonl` and `data/evaluation/independent_v1.jsonl` (checksummed, bytes exempt from
  line-ending normalisation).
- `benchmarks/independent_initial.json`, `audit_probes_initial.json`, `evaluation_first_run.json`.
- Do not tune detectors against evaluation failures; post-fix runs are regression, not held-out accuracy.

## Owner actions, in order
1. Fill candidate name and roll number in `SUBMISSION.md` and `README.md`.
2. Create the GitHub repository, push, wait for `ci` (first real Linux and Docker evidence).
3. Optionally deploy the dashboard in demo mode (`DEPLOYMENT.md` section 3).
4. Add the repository link, freeze the commit (section 7), submit before 6 December 2026, 2:00 PM IST.
5. Compare the project with the official problem brief if available; it was not checked here.

## Known open items
Detection errors and security limits: `README.md`, "Known limitations". Docker, CI and hosting unverified.
The 100,000-call benchmark predates the audit fixes. No human review.
