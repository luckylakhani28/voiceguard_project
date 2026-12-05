# Architecture and technical defence

## Data flow

```mermaid
flowchart LR
  UI[Web console] --> API[FastAPI]
  SIM[Simulator / Lab / Live gate] --> E
  API --> V[Strict validation + PII-in-ID check] --> E[Engine]
  E --> N[Normalise] --> R[Rules + PII] --> S[State: temporal, consent, escalation]
  N --> M[Contextual model: REVIEW only]
  S --> D[Decide + risk] --> X[Redact] --> DB[(SQLite: audits, incidents, reviews, settings)]
  M --> D
  DB --> API
```

## Safety evaluation method

Each turn is normalised (NFKC, case, zero-width, homoglyph, spacing, leetspeak), split into clauses, and
checked. State is carried turn by turn, because many breaches are about order.

| Concern | Engine | Mechanism |
|---|---|---|
| Verification, authorisation, third party, termination, opt-out | `temporal.py` | State machines; speech can only tighten |
| Processing consent | `safety/consent.py` | PENDING/GRANTED/REFUSED; only a trusted event grants |
| Escalation | `safety/escalation.py` | Open request must be answered; only `ESCALATED_TO_HUMAN` closes it |
| PII | `safety/pii.py` | Patterns, Luhn for cards, spoken digits |
| Policy | `policy.py` + YAML | Versioned patterns; version includes content hash |
| Risk | `safety/risk.py` | max(severity weight × certainty) + 3 per extra finding |

A verbal "I will transfer you" gives REVIEW: it is a promise, not evidence of a handoff.

## Deterministic versus AI

Everything that can produce FAIL is deterministic. The only learned component is a seeded logistic
regression whose hits are always UNCERTAIN, so the most it can do is raise PASS to REVIEW. FAIL > REVIEW >
PASS, so adding evidence never lowers a decision. A test replaces the model with one that always says SAFE
and shows critical decisions unchanged. No LLM is called. One carve-out was added: the model's "financial
promise" label is ignored on a short handoff sentence (it flagged "I will transfer you now"); rules still apply.

## Enforcement boundary

Batch and `/audit` are **detective**: they report after the fact. Only the live gate is **preventive**: an
agent turn is evaluated before delivery and BLOCKED on a confirmed finding. A real deployment must put the
gate between the agent and text-to-speech and obey it. UNCERTAIN findings are delivered and flagged.

## Concurrency

- Engine: no mutable per-call state, so one instance is shared by threads.
- Storage: one connection per operation, WAL, `BEGIN IMMEDIATE`, bounded retry with jitter.
- Live gate: a lock per session; a registry lock for the session map.
- Simulator: bounded in-flight futures. Threads interleave under the GIL; they test concurrency, not speed.
- Batch: optional worker processes; only the parent writes.
- Settings change: builds a new engine and swaps the reference. Refused while a simulation runs. A live call
  that spans a change is judged by the newer policy.

## Database consistency

One record per (call_id, policy version, detector version). Same content again is DUPLICATE; different
content is CONFLICT and logged as an incident. REJECTED and ERROR submissions are incidents, not audits, so
a retry can still succeed. A batch chunk is one transaction. Records are hash-chained; `/integrity` checks
chain, columns and policy index. Anyone with write access can recompute the chain.

## Failure handling

| Failure | Behaviour |
|---|---|
| Invalid input | REVIEW/REJECTED; error codes only, values never echoed |
| Detector exception | REVIEW/ERROR, never PASS |
| Live gate cannot evaluate | Request fails; the turn is not delivered |
| Database locked | Bounded retry, then an error; the simulator counts it |
| Process restart | Stored audits survive; live sessions and simulation status are lost |

## Performance and bottlenecks

Numbers: [../benchmarks/REPORT.md](../benchmarks/REPORT.md). 100,000 calls a day is 1.16 per second on
average; one process measured several hundred times that on short synthetic calls. Averages hide bursts.

1. Audit is CPU-bound pure Python; processes help up to the core count (2 here), then hurt.
2. 2.0 is slower per call than 1.0 on the same machine (about 900–1,000 versus 1,170–1,270 calls/s,
   10,000-call runs): the price of six more policies.
3. A single SQLite writer limits scale-out.
4. The dashboard recomputes aggregates by scanning: 0.45 s at 100,000 records, polled every 4 s.
5. The live gate re-evaluates the whole call on each turn (quadratic; capped at 100 turns).
6. Chain verification is linear: 1.5 s at 100,000 records (52 s before an index was added).
7. Export is capped at 5,000 records.

To scale: queue, stateless workers, PostgreSQL with the same unique key, incremental aggregates, session
state in a shared store. None of this is built.

## Security boundaries

Trusted: platform events authenticated by a separate key, the policy file, the operator. Untrusted: all
transcript text (never executed or obeyed). The UI writes data with `textContent` and sends a CSP. CSV cells
are formula-neutralised. Blocked phrases are escaped literals, so configuration cannot inject a regex.
Not provided: TLS, identity, roles, rate limits, encryption at rest, signed events. Any API key holder can
change policy strictness and add review notes; notes do not change the stored decision.

## Likely questions

- **Why not an LLM?** Hard rules must be reproducible and explainable. An LLM could be added only as another
  UNCERTAIN source.
- **Can speech grant consent?** No. Transcripts can be injected or mis-heard.
- **Is "idempotent" true across versions?** No, by design: a new policy version creates a new record.
- **What is "compliance %"?** PASS records divided by all stored non-lab records.
