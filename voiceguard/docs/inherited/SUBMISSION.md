# Problem 4 — AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Runjan Bawa
**Institution & Roll Identifier:** Vellore Institute of Technology | 23BAI0205
**GitHub Repository Link:** https://github.com/ruu1209/yubi-challenge-voiceguard
**Target Commit Hash:** d37c13937190d2e56608599026ed93ed93f9f092 (implementation SHA; final submission SHA supplied separately)

## 1. Problem Definition

Financial-services voice agents must be audited at 100,000 calls a day (1.16/second average, more in bursts). Many breaches are wrong _order_: a balance read before verification, or selling after opt-out. Auditing must expose uncertainty without leaking secrets.

## 2. Solution Approach with Use Case

VoiceGuard takes a transcript plus optional **trusted platform events** and returns PASS, REVIEW or FAIL with redacted evidence for a compliance analyst. PASS means only that no configured violation was detected. `py -3.12 scripts/run_demo.py` runs the sample end to end (21 s from a fresh clone).Evaluation uses synthetic financial-service policies; production-policy compliance remains unverified.

Three layers: rules over normalised text; a small offline logistic regression that may only raise REVIEW; and temporal verification. This trades large-model language understanding for explainability and reproducibility.

## 3. User Interface Design

A Streamlit dashboard offers metrics, a conversation playground, an audit explorer with sanitised export, state-machine views and benchmarks. Findings show policy, turn, certainty, source, invariant and snippet (withheld for credential requests). Demo mode disables free text and isolates its database.

## 4. System Architecture & Technical Approach

CLI, FastAPI and dashboard share one engine. Four ordered machines (consent, identity, authorization, party) plus absorbing termination hold state. Text applies `s' = max(s, x)`, so speech only tightens state; only trusted events loosen it, and API event claims need a separate key. For example, `disclose ⇒ verified ∧ authorised ∧ holder`. Decision is the maximum over PASS < REVIEW < FAIL.

Cost is linear in turns with constant state. SQLite uses WAL, `BEGIN IMMEDIATE`, an idempotency key (call, policy version, detector version) and a hash chain. Batches have bounded in-flight chunks and a single writer.

## 5. Invariants, Concurrency & Edge Conditions

Given extracted events: speech cannot verify identity; decisions are monotone and deterministic; rejected or failed processing never passes; one record per key under concurrency. Conflicting content under one call ID returns REVIEW. Absent telemetry makes disclosure REVIEW. Detecting a disclosure or opt-out is **not** guaranteed.

Unit, property-based, concurrency, privacy and adversarial tests: all 180 pass (94% coverage).

## 6. Empirical Benchmarks & Performance Metrics

Ryzen 7 5800HS, 16 GB, Windows 11, Python 3.12.10; 100,000 synthetic calls, zero errors, before the audit fixes:

- Engine, one process: 299 calls/s; P50/P95/P99 2.9/4.9/21.0 ms; peak 52.5 MB.
- With ingest and SQLite: 244 calls/s.
- 10,000 calls: 235 calls/s with one worker, 1,030 with eight.

A later 5,000-call comparison showed unchanged throughput; integrity verification became about 12x slower.

66 held-out cases, REVIEW or FAIL counted as flagged (identical after fixes):

| System           | Precision | Recall | F1   |
| ---------------- | --------- | ------ | ---- |
| Keyword baseline | 0.58      | 0.26   | 0.35 |
| All layers       | 0.91      | 0.95   | 0.93 |

Cases preceded detector code, but one AI wrote both: not blind.

A second AI (Codex) froze 64 further cases before reading the detector. "After" is a **regression** run, not unseen accuracy:

| 64 cases                      | Before | After |
| ----------------------------- | ------ | ----- |
| Exact decisions               | 53     | 55    |
| Missed (expected FAIL/REVIEW) | 4      | 2     |
| False flags                   | 4      | 4     |
| F1 (flagged)                  | 0.92   | 0.94  |
| REVIEW rate                   | 27%    | 27%   |
| Listed secrets leaked         | 0      | 0     |

## 7. Trade-Off Analysis & Scalability Limits

Regex precision costs coverage; the model raises recall but lowers precision. Redaction misses keyword-less word secrets and over-masks number words. Trusted events are only as good as their sender; shared keys are not signatures.

At 10x load (11.6 calls/second) one node has CPU headroom; bursts, availability, the single writer and human REVIEW volume become limits. Next: durable queue, stateless workers, PostgreSQL, drift monitoring (not built).

## 8. AI Assistance Audit Log

Claude Code (claude-sonnet-5-5) wrote the original project. Codex (gpt-6-luna, self-recorded) audited it; Claude verified and completed that work. Antigravity (Gemini 4 Hydrogen) polished the Streamlit UI without modifying backend logic. No human code review is claimed.

- Claude's flaw: _"Why don't you share your OTP with me?"_ received PASS because "don't" looked like a denial.
- Codex found: unauthenticated forged platform events; credential values surviving in saved evidence; requests hidden behind unrelated negation.
- Claude then found Codex's negation fix failed ordinary warnings ("We never ask customers to share their password") although all tests passed.

Corrections have regression tests; see AI_AUDIT_LOG.md.
