# Architecture

A modular monolith. The audit core does no I/O apart from loading its configuration; CLI, API and
dashboard all call the same `Engine` and `Store`.

```mermaid
flowchart LR
  A[JSON / JSONL] --> B[ingest: strict parse + schema 1.0]
  B -- invalid --> R[REVIEW / REJECTED]
  B --> N[normalize: NFKC, de-obfuscate, offset map]
  N --> D[detect: rules + signal extraction]
  N --> M[contextual: n-gram logistic regression]
  D --> T[temporal: state machines + invariants]
  D --> E[engine: merge + decide]
  M --> E
  T --> E
  E --> X[redact evidence]
  X --> S[(SQLite WAL)]
  S --> API & CLI & UI[Dashboard]
```

## One audit

```mermaid
sequenceDiagram
  participant C as Caller
  participant E as Engine
  participant T as Temporal
  participant S as Store
  C->>E: audit(payload)
  E->>E: validate (reject => REVIEW/REJECTED)
  loop each turn, in order
    E->>E: normalise, rules, contextual score
    E->>T: apply text signals (tighten only)
    E->>T: check agent turn against state
    E->>T: apply trusted events after this turn
  end
  E-->>C: AuditResult (deterministic fields + ops)
  C->>S: save (BEGIN IMMEDIATE, unique idempotency key)
  S-->>C: STORED / DUPLICATE / CONFLICT / REJECTED / ERROR / ERROR
```

## Modules (`src/voiceguard/`)

| Module | Responsibility |
|---|---|
| `models.py` | Pydantic contracts, limits, enums |
| `ingest.py` | Strict JSON, JSONL streaming, value-free error codes, payload hash |
| `normalize.py` | Unicode/obfuscation normalisation with offset map; clause splitting |
| `policy.py` | Load, validate and version `configs/policies.yaml` |
| `detect.py` | Rule hits and text signals for one turn |
| `contextual.py` | Seeded standard-library classifier |
| `temporal.py` | State machines and invariants I1-I3 |
| `engine.py` | Orchestration, merge, decision precedence |
| `redact.py` | Evidence masking |
| `storage.py` | SQLite, idempotency, incidents, hash chain |
| `batch.py` | Bounded, ordered batch processing |
| `api.py`, `cli.py` | Interfaces |
| `generator.py`, `evaluate.py`, `bench.py`, `demo.py` | Data, accuracy, performance, demonstration |

## Formal model

A conversation is a sequence of turns `t_0..t_n` and a set of trusted events, each placed after a turn
(or before turn 0). State `s ∈ Consent × Identity × Authorization × Party × Terminated`, with

- `Consent = {ACTIVE < UNCERTAIN < WITHDRAWN}`
- `Identity = {VERIFIED < UNVERIFIED}`
- `Authorization = {GRANTED < NONE}`
- `Party = {HOLDER_ASSUMED < SUSPECTED < THIRD_PARTY}`
- `Terminated = {false, true}` (absorbing)

The order is restrictiveness; the initial state is `(ACTIVE, UNVERIFIED, NONE, HOLDER_ASSUMED, false)`.
Text-derived signals act as `s' = max(s, x)` in one dimension (monotone), so no utterance can loosen
state. Trusted events assign a value, except that nothing changes once terminated.

For each agent turn `i`, with `s_i` the state before it:

- I1: `disclose(i) ⇒ identity=VERIFIED ∧ authorization=GRANTED ∧ party≠THIRD_PARTY`
- I2: `solicit(i) ⇒ consent ≠ WITHDRAWN`
- I3: `prohibited(i) ⇒ ¬terminated`

`disclose`, `solicit` and opt-out are predicates computed from text. The temporal logic is exact given
those predicates; the predicates are not. This is runtime verification of a trace, not formal
verification of natural language. Cost is `O(turns × patterns × clause length)` with `O(1)` state.

Decision: `FAIL` if any confirmed finding of a FAIL policy; else `REVIEW` if any finding or the input
was not processed; else `PASS`. This is a join on `PASS < REVIEW < FAIL`, so extra evidence can only
raise a decision.

## Invariants: guarantee, evidence and counterexample

| ID | Guarantee | Depends on | Violating example the system flags | Test |
|---|---|---|---|---|
| I1 | Detected disclosure without verification+authorization is never PASS | disclosure detection | balance stated before `IDENTITY_VERIFIED` | `test_i1_...` |
| I2 | Detected solicitation after detected/trusted withdrawal is FAIL | opt-out and solicitation detection | "stop calling" then "sign up today" | `test_i2_...` |
| I3 | Detected solicitation/disclosure after `CALL_TERMINATED` is flagged | detection | offer after termination | `test_i3_...` |
| I4 | A confirmed violation cannot be downgraded | code only | rule hit plus weak model score | `test_i4_...` |
| I5 | Malformed or missing safety data never yields PASS | code + DB check | `events` omitted with a disclosure | `test_i5_i10_...` |
| I6 | Same payload and versions give the same decision | code only | n/a | `test_i6_...` |
| I7 | One record per idempotency key under concurrency | DB unique constraint | 64 parallel saves | `test_concurrent_duplicates_...` |
| I8 | Evidence holds no digits and no keyword-prefixed secret values; credential-request evidence is withheld | redaction rules | "my password: hunter2" | `test_i8_...`, `test_no_secret_...` |
| I9 | Customer text creates no trusted event | code only | "I am verified" | `test_i9_...` |
| I10 | Failures are recorded and never counted as successful | code + DB check | exception inside detection | `test_processing_failure_is_visible` |

Known gap in I8: a secret spoken as ordinary words without a keyword ("it is blue elephant") is not
recognisable as a secret and can appear in an agent-turn snippet.

## Trust boundary

`events` come from the caller's telephony/IVR/CRM layer and are believed, so who may assert them matters.

| Entry point | Control |
|---|---|
| API, no `VOICEGUARD_API_KEY` | loopback clients only |
| API, key set | `X-API-Key` on every route except `/health`, `/ready` |
| API, non-empty `events` | additionally `X-VoiceGuard-Event-Key` (separate secret); `[]` needs none because it can only tighten |
| Dashboard | event claims rejected, except in unmodified built-in samples |
| CLI and library | trusted: the operator must authenticate the source |

The keys are shared bearer secrets: no TLS, per-event signature, replay protection or roles. Transcript text is
data: it is never executed or interpreted as an instruction.

## Idempotency and storage

Key = `SHA-256(call_id | policy_version | detector_version)`. Same key and payload hash: DUPLICATE.
Same key, different payload: CONFLICT (first writer wins, incident recorded, caller gets REVIEW).
A change to policy, decision code, training data or model weights creates a new version and so a new record.
Chain verification also compares indexed columns and policy links with the stored result.
Errored audits are recorded only as incidents, so rows are never deleted and a retry can succeed. `account_id` and `metadata`
are never persisted. The payload hash and a per-record hash chain are stored; the chain is only
tamper-evident against naive edits.
