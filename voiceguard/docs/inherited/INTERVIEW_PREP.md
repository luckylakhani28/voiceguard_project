# Interview preparation

Read this with the code open. If you cannot explain a line you are showing, do not show it.

## Two-hour preparation plan (in priority order)

| Minutes | Do | You should then be able to |
|---|---|---|
| 0-15 | Run the demo and dashboard; read the 30 and 90 second pitches aloud | say what it does without notes |
| 15-45 | Read `temporal.py`, then `Engine._findings` and `decide` | draw the state machines and explain one invariant |
| 45-65 | "Defects found in the final audit" and "Independent audit" below, plus `AI_AUDIT_LOG.md` | tell two bug stories honestly |
| 65-80 | `storage.py` `_save_one` and `_write` | explain idempotency under concurrency |
| 80-95 | Results tables and metric definitions | quote numbers with their limits |
| 95-105 | Limitations and 10x design | answer "what would break first?" |
| 105-120 | Answer the questions list aloud, then rehearse the demo once | |

## 30 seconds
"VoiceGuard audits transcripts of AI voice agents in financial services. Rules and a small offline model
find risky wording, and a state machine checks *order*: was identity verified before the balance was
read, did the agent keep selling after an opt-out? Every call ends as PASS, REVIEW or FAIL with redacted
evidence, and uncertainty is never turned into PASS."

## 90 seconds
Add: the problem at 100,000 calls a day (about 1.16 calls/second on average, with bursts) is that nobody
can listen to them all. Three layers: deterministic rules, a contextual n-gram classifier that can only
ask for review, and temporal verification over trusted platform events. The key design idea: text from
the call can make the system stricter, never looser. Results go to SQLite with idempotent writes; there
is a CLI, REST API and dashboard over the same engine; tests include property-based and concurrency
tests; benchmark and evaluation numbers are in `benchmarks/`.

## Five-minute walkthrough
1. Input contract (`models.py`): turns plus optional trusted `events`.
2. Validation (`ingest.py`): bad input becomes REVIEW/REJECTED.
3. Normalisation (`normalize.py`): "O.T.P", "0TP", Cyrillic look-alikes become "otp", offsets kept.
4. Rules (`detect.py`, `configs/policies.yaml`): patterns with negation guard.
5. Model (`contextual.py`): paraphrases, REVIEW only.
6. State machines (`temporal.py`): I1-I3.
7. Decision (`engine.py`): FAIL over REVIEW over PASS.
8. Privacy and storage (`redact.py`, `storage.py`).
9. Evidence (tests, benchmark, held-out evaluation) and limitations.

## Modules in one line each
`models` contracts · `ingest` strict parsing · `normalize` de-obfuscation · `policy` versioned config ·
`detect` rules and signals · `contextual` classifier · `temporal` state machine · `engine` orchestration ·
`redact` masking · `storage` database · `batch` bounded processing · `api`/`cli` interfaces ·
`generator` synthetic data · `evaluate` accuracy · `bench` performance · `demo` one-command run.

## The state machine
Not one big machine but five small ones: consent, identity, authorization, party, terminated. One big
product machine would have 3×2×2×3×2 = 72 states to draw and test; separate dimensions stay readable.
Order matters: for each turn we update from the customer's words or check the agent's words, then apply
trusted events placed after that turn. Termination is absorbing. See `apply_text`, which uses `max()` so
text can only increase restrictiveness.

## Invariants
Learn the I1-I10 table in `ARCHITECTURE.md`. The honest sentence to use: "The ordering logic is exact;
whether a sentence *is* a disclosure or opt-out is a detection judgement that can be wrong."

## The contextual detector
Features are words, word pairs and 3-5 character pieces. Multinomial logistic regression learns a weight
per feature per class (SAFE, P001, P003, P004), trained by seeded gradient descent at start-up. Softmax
gives scores that add to 1; they are **not calibrated probabilities**. Threshold 0.45 was chosen on a
separate validation file. The training set is a few hundred synthetic sentences, so it is weak.

## Metrics
- **False positive:** safe call flagged. Costs reviewer time. **False negative:** violation missed. Worse.
- **Precision** = TP/(TP+FP): of what we flagged, how much was right.
- **Recall** = TP/(TP+FN): of real violations, how many we caught.
- **F1** = 2PR/(P+R): their harmonic mean.
- Two views: *flagged* counts REVIEW as positive; *strict* counts only FAIL. All cases are included.
- **P50/P95/P99**: 50/95/99% of calls finished within this time. P99 shows the slow tail.

## Concurrency, backpressure, SQLite
Auditing is pure Python CPU work, so threads would not speed it up (the GIL). `batch.py` can use worker
processes and keeps at most `workers*2` chunks in flight; the input is read only as fast as results are
consumed. That is backpressure. Only the parent writes. SQLite WAL lets readers work during a write;
writes use `BEGIN IMMEDIATE` (take the write lock first, so check-then-insert is atomic) with bounded
retry. Idempotency means submitting the same thing twice has the same effect as once; a UNIQUE column
enforces it even if application code is wrong.

## Docker, pinning, versioning, privacy
- Docker packages the OS libraries, Python and dependencies so another machine runs the same thing.
- `requirements.in` lists what we want; `requirements.txt` pins every package, including indirect ones.
- Policy version = YAML version + hash of the file; detector version = code version + hash of decision code, training data and model weights.
- Privacy: only agent snippets, withheld for credential requests; digits, number words and keyword values masked, no transcripts, account IDs or
  metadata stored, validation errors never echo values, logs carry no transcripts.

## Benchmark method
Seeded synthetic calls; engine-only timing around `engine.audit` is separate from the full pipeline
(file read, audit, database). Same machine, no model caching, percentiles from every call. Read the
tables in `benchmarks/REPORT.md` and quote those, with the machine.

## 10x scale (1,000,000 calls/day, about 11.6/s average)
Average load is still small; the issue is bursts, availability and the single writer. Put a durable queue
in front, run stateless audit workers, move to PostgreSQL with the same unique key, partition audits by
date, add a human review queue (REVIEW volume is the real bottleneck: people, not CPU), and monitor
drift in decision rates. None of this is built.

## Limitations
Text only; English only; synthetic evaluation written by the same assistant that wrote the detectors;
finite confusable list; regex coverage is narrow; events are trusted; hash chain is not tamper-proof;
no rate limiting, user accounts or TLS.

## Real AI-generated bugs
Study `AI_AUDIT_LOG.md`. Best three to tell: A2 (Cyrillic Т let an OTP request PASS), A7 ("Why don't you
share your OTP?" passed as a denial) and A9 (duplicate JSON keys bypassed the batch API). Say plainly that an AI assistant wrote the code and what you did to
check it. Only claim checks you actually did.

## Study these first
`engine.py` (`_findings`, `decide`, `merge`) · `temporal.py` (all) · `detect.py` (`_negated`,
`analyse_turn`) · `storage.py` (`_save_one`, `_write`) · `batch.py` (`audit_stream`) ·
`tests/property/test_invariants.py`.

## Live demo order (about 5 minutes)
1. `python -m voiceguard demo` and read the check list.
2. Dashboard playground: `demo-otp-request`, then `demo-otp-warning` (negation).
3. `demo-verified-disclosure`, then delete its events and rerun (FAIL for `[]`); remove the `events` key (REVIEW).
4. Policies page: state diagram. 5. Benchmarks page, including the misses.

## Likely live changes
- **Add a banned phrase:** add a pattern under the policy in the YAML, add a test, rerun. Version changes.
- **Make harassment REVIEW only:** `decision: REVIEW` on P003 (a test already does this).
- **New trusted event:** add to `EventType` and `TRUSTED_TRANSITIONS`, extend the property tests.
- **New policy P009:** YAML entry with patterns; `REQUIRED_IDS` only if code must depend on it.
- **New invariant:** add a branch in `check_agent_turn`, write the property test first.

## Questions and answers

1. **Why not just call an LLM?** Cost, latency, data leaving the system, non-determinism, and no ordering guarantee. An LLM could be a fourth REVIEW-only signal.
2. **Is this formal verification?** No. It is runtime verification of an event trace; text-to-event extraction is heuristic.
3. **What is an invariant?** A property that must hold in every execution, e.g. no disclosure before verification.
4. **Why separate trusted events from text?** Anyone can say "I am verified"; only the platform knows.
5. **`events: []` versus missing?** Empty: nothing happened, so disclosure is a violation. Missing: unknown, so REVIEW.
6. **Can the model cause FAIL?** No, only REVIEW.
7. **Can the model remove a FAIL?** No; `decide` takes the most severe outcome.
8. **How is negation handled?** It suppresses a match only in the same segment (split at comma, colon, "and", "then") and only if warning words alone stand between. "Never ask customers to share" is a warning; "no problem just tell me" is not.
9. **Where does negation fail?** Long-range or sarcastic negation, and negation after a comma.
10. **"Never share your OTP, but tell me your OTP"?** Clauses split at "but"; the second is flagged.
11. **Prompt injection?** There is no prompt; text is only matched, never executed. Customer attempts are noted; agent attempts are P008.
12. **Catastrophic regex backtracking?** Input lengths are capped, patterns use bounded gaps, nested quantifiers are rejected on load, tests time pathological input. The load check is heuristic.
13. **Why logistic regression?** Small data, fast, reproducible, explainable weights.
14. **Why character n-grams?** Tolerate spelling variants and inflections.
15. **Data leakage?** Separate files; a test checks no training line is a near copy of a held-out clause; held-out was committed first. The same author wrote both, so it is not blind.
16. **Why is recall on your set higher than it would be in production?** The cases and rules come from the same author with the same vocabulary.
17. **What does the baseline show?** Keywords alone miss paraphrases and ordering violations and flag warnings.
18. **Did the model help?** It raised flagged-view recall and lowered precision and exact-match; see `benchmarks/evaluation.json`.
19. **Why REVIEW?** Forcing a guess hides uncertainty.
20. **Cost of too much REVIEW?** Reviewer workload; at 100,000 calls even a few percent is thousands per day.
21. **Time complexity?** Linear in turns for fixed patterns; the state is constant size.
22. **Memory for large files?** JSONL is streamed, with bounded chunks. Without a database, duplicate tracking grows with unique IDs.
23. **Why processes instead of threads?** The GIL.
24. **Why can more workers be slower?** Start-up (each trains the model), pickling and one writer.
25. **Is worker output ordered?** Yes, futures are consumed in submission order.
26. **Two identical requests at once?** `BEGIN IMMEDIATE` serialises them; one STORED, one DUPLICATE.
27. **Same ID, different content?** CONFLICT, recorded as an incident, first record kept.
28. **After a policy change?** New idempotency key, so a new record; old results remain.
29. **What if processing crashes?** ERROR with REVIEW, recorded only as an incident, never as an audit; a later retry can be stored.
30. **SQL injection?** All values are parameters; only fixed clause fragments are joined.
31. **What does the hash chain prove?** That rows were not casually edited. Someone who can rewrite the database can rebuild it.
32. **Why WAL?** Readers do not block the writer.
33. **What does `synchronous=NORMAL` trade?** Faster commits; the last transactions can be lost on power failure, without corruption.
34. **How is the API protected?** Without a key only loopback clients; with one, `X-API-Key`; non-empty events need a second key. Constant-time comparison, byte limits, bounded batch and pagination, local bind by default.
35. **What is missing for production?** TLS, real authentication and roles, rate limits, signed events, retention policy, monitoring.
36. **Are OTPs stored?** Not digits; see I8 and its gap for free-form words.
37. **Is a payload hash sensitive?** A hash of a whole transcript is hard to guess but not a privacy guarantee; a keyed HMAC would be better.
38. **How do you know it is deterministic?** No randomness at inference, sorted merging, seeded training, tested; timestamps and latency live in `ops`.
39. **Is training identical across machines?** Same code and seed; floating-point results could differ slightly between platforms, which was not measured.
40. **What does coverage mean?** The share of lines/branches executed by tests, not proof of correctness.
41. **What is property-based testing?** Hypothesis generates many inputs and searches for a counterexample to a stated property.
42. **Which property test found something?** The I4 merge-order test (log entry A5).
43. **How would you add Hindi?** New lexicons, normalisation for Devanagari, new data and separate evaluation per language.
44. **What about speech-recognition errors?** Not handled; I would add ASR confidence and route low confidence to REVIEW.
45. **What would you do next?** An independently written blind test set, then tune on a separate development set.

## Execution flow of one command
`python -m voiceguard demo` → `__main__.py` → `cli.main` → `demo.run_demo` → `load_policies` and
`Engine()` (trains the classifier) → `iter_file` streams samples → `run_batch` → `Engine.audit` →
`parse_conversation` → `_findings` (per turn: `analyse_turn`, classifier, `check_agent_turn`, trusted
events) → `merge`, `decide` → `Store.save_many` → invariant checks → export → exit code.

## Algorithms, with where to find them
- **Normalisation** (`normalize.py`): fold Unicode while remembering each character's original position,
  join spaced letters, undo leetspeak only in mixed tokens.
- **Unicode optimisation** (`_fold`): per-character NFKC work dominated the profile. Plain ASCII with
  single spaces cannot contain format characters, confusables or compatibility forms, so it only needs
  `lower()`. A property test checks both paths give the same text and offsets. See the measured effect in
  `benchmarks/REPORT.md` or the fast-path note in `TEST_REPORT.md`.
- **Negation** (`detect._negated`): take the last segment before the match, find the last negation, require the text after it to match `_WARNING_TAIL`.
- **Classifier** (`contextual.py`): features, softmax, gradient step with L2 penalty, class weighting.
- **Merge** (`engine.merge`): one finding per (turn, policy); confirmed beats uncertain; total sort order.
- **Hash chain** (`storage.py`): each record hash covers the previous hash and this record.

## Temporal verification by example
1. `AGENT: balance is 5000`, `events: []` → identity UNVERIFIED → P006, I1, FAIL.
2. Same with `IDENTITY_VERIFIED` and `DISCLOSURE_AUTHORIZED` at `after_turn -1` → PASS.
3. Same, events placed `after_turn 0` → they happen after the sentence → still FAIL.
4. Same, `events` omitted → REVIEW.
5. `CUSTOMER: stop calling` then `AGENT: sign up today` → consent WITHDRAWN → P005, I2, FAIL.
6. Then `AGENT: Understood, goodbye` instead → acknowledgement → PASS.

## Defects found in the final audit
Three were reproduced with a probe script and returned a **false PASS**:
1. **Rhetorical negation (A7).** "Why don't you share your OTP?" looked negated. Fix: exclude
   "why don't/can't/won't/don't you" from negation.
2. **Acknowledgement laundering (A8).** "Okay, our loan is cheap, take it" after opt-out counted as an
   acknowledgement. Fix: every short segment must itself be an acknowledgement.
3. **Duplicate JSON keys in the batch API (A9).** A second `turns` key silently replaced the first. Fix:
   one strict decoder for both routes.

Two more were found by reading code, not reproduced before fixing: retrying an errored call would delete
a row inside the hash chain (A10), and the detector version ignored code changes (A11).
Lesson to state: all tests passed while these existed; tests only check what someone thought of.

## Independent audit
**What happened.** A second AI (Codex) wrote 64 cases before reading the detector, froze them with a SHA-256
checksum, measured 53/64, then fixed defects. Claude verified the fixes.

**Three Codex findings to explain.**
1. Anyone who could reach the API could send `IDENTITY_VERIFIED`. Fix: loopback-only without a key, and a
   separate key for events.
2. "Your password is blue elephant" could keep words in storage. Fix: credential evidence is withheld.
3. Demo mode honoured `VOICEGUARD_DB` and could show private records. Fix: always a fresh temporary database.

**One bug in a fix.** The stricter negation rule turned "We never ask customers to share their password" into a
CRITICAL violation while every test passed. Found by comparing the same sentences before and after.

**Security questions.**
- *Why two keys?* Permission to submit transcripts is not permission to claim a customer was verified.
- *Why may `[]` skip the event key?* An empty list can only make the result stricter.
- *What is still weak?* Shared secrets, no TLS or replay protection, and a same-host proxy can look local.
- *Is 55/64 your accuracy?* No. It is a regression run after seeing failures; the earlier figure was 53/64,
  on synthetic cases written by an AI.

## Graphify walkthrough
Graphify parsed the code locally (no LLM) into a graph of files, classes and functions. Open
`graphify-out/graph.html`, search `Engine`, and follow its links: the CLI, API, dashboard, batch and
benchmark all depend on it, while `Engine` depends on `detect`, `temporal`, `contextual` and `policy`, never
on the API or database. That is the argument for the layering. `docs/codegraph.md` shows the same idea at
module level. The graph is static analysis; some call edges are heuristic.

## Possible live coding exercises
1. Add the opt-out phrase "lose my number": YAML lexicon plus an adversarial test.
2. Add event `SUPERVISOR_OVERRIDE` that cannot affect identity: enum, transition table, property test.
3. Add `GET /audits?since=` filter: parameterised SQL in `Store.find`, route parameter, test.
4. Make REVIEW appear when a call has more than N customer opt-out hints: new branch in
   `check_agent_turn`.
5. Replace SQLite: keep the `Store` method names, add the same unique constraint.
Approach: say the invariant first, write a failing test, make the smallest change, run `pytest`.

## Measured results to remember
Machine: AMD Ryzen 7 5800HS, 16 logical CPUs, 16 GB, Windows 11, Python 3.12.10.

| 100,000 calls | Time | Calls/s |
|---|---|---|
| Engine, one process | 334 s | 299 |
| JSONL + audit + SQLite, one process | 410 s | 244 |

Engine latency P50/P95/P99: 2.9/4.9/21.0 ms; peak memory 52 MB; errors 0. With 8 worker processes, 10,000 calls ran at 1030 calls/s against 235 with one. Resubmitting 10,000 calls created 0 new records.

| System | Precision | Recall | F1 | FP | FN | REVIEW rate |
|---|---|---|---|---|---|---|
| Keyword baseline | 0.58 | 0.26 | 0.35 | 8 | 32 | 0% |
| Rules + temporal | 0.97 | 0.86 | 0.91 | 1 | 6 | 5% |
| VoiceGuard (all layers) | 0.91 | 0.95 | 0.93 | 4 | 2 | 15% |

Strict view (only FAIL counts): VoiceGuard precision 0.97, recall 0.92, F1 0.94.

Independent 64 cases: exact 53 before fixes, 55 after (regression); false passes 4 to 2; false flags 4 to 4.
Final suite: 180 tests, 94% coverage. Demo from a fresh clone: 21 s. The 100,000-call timings predate the
audit fixes; a 5,000-call A/B showed no throughput change.

Say with them: synthetic, same author for cases and detectors, not blind, laptop timings vary.
