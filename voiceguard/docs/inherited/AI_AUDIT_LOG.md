# AI assistance audit log

Only events that actually happened during development. The original implementation, tests, synthetic data
and documents were written by Claude Code (`claude-sonnet-5-5`). On 3 December 2026, Codex
(`gpt-6-luna`) independently audited the existing work, authored a frozen 64-case evaluation before
reading detector code or existing evaluation cases, found and fixed defects, and added regressions.

Claude then completed verification (A19 onwards). The final suite is 180 tests; see `TEST_REPORT.md`.

## A1. Redactor could not even be imported (variable-width look-behind)
- **Task:** privacy redaction (`src/voiceguard/redact.py`).
- **Generated approach:** `(?<=\b(?:password|passcode|mpin|code)\b)` to keep the keyword and mask its value.
- **Defect:** Python's `re` requires fixed-width look-behind. Import raised `re.error`, so nothing ran.
- **Reproduction:** `python -c "import voiceguard.redact"` on the first version.
- **Diagnosis:** the alternation has branches of different lengths (4 to 8 characters).
- **Correction:** capture the keyword and connector as group 1 and re-emit it.
- **Regression test:** `tests/unit/test_core.py::test_redaction_masks_credentials`.

## A2. Cyrillic-obfuscated OTP request received PASS
- **Task:** de-obfuscation (`src/voiceguard/normalize.py`).
- **Generated approach:** a hand-written confusable-character map.
- **Defect:** the map had Cyrillic О and Р but not Т, so "О.Т.Р" normalised to "oтp" and passed.
- **Reproduction:** audit the `demo-obfuscated` sample on the first version: decision PASS.
- **Diagnosis:** incomplete map; no test had exercised each letter of the main credential words.
- **Correction:** added Cyrillic and Greek look-alikes. The map is still a finite list, not full Unicode TR39.
- **Regression test:** `tests/adversarial/test_adversarial.py::test_obfuscated_credential_requests`.

## A3. Conflicting duplicate call ID was reported to the batch caller as PASS
- **Task:** idempotency (`src/voiceguard/batch.py`).
- **Generated approach:** storage correctly refused the second payload, but the batch layer passed the
  freshly computed result through unchanged.
- **Defect:** the summary table and export showed `PASS` for a submission that was never accepted.
- **Reproduction:** run the demo samples; the last `demo-safe` line showed `PASS ... CONFLICT`.
- **Diagnosis:** the "not accepted" outcome lived beside the result instead of inside it.
- **Correction:** `as_conflict()` rewrites it to REVIEW/REJECTED; the API reuses the same path.
- **Regression test:** `tests/integration/test_pipeline.py::test_conflicting_payload_is_never_pass`.

## A4. A denial of a threat was reported as a threat
- **Task:** P003 patterns (`configs/policies.yaml`).
- **Generated approach:** negation is only searched *before* the matched phrase.
- **Defect:** "We will not send anyone to your house." was FAIL, because the match starts at "we" and the
  "not" sits inside it.
- **Reproduction:** `pytest tests/adversarial -k "negation"` on the first version (1 failure).
- **Diagnosis:** modal-initial patterns swallow their own negation.
- **Correction:** negative lookahead for `not|never` directly after the modal in both such patterns.
- **Regression test:** `test_negation_and_warnings_pass[We will not send anyone to your house.]`.

## A5. Finding merge was not order-independent
- **Task:** aggregation (`engine.merge`).
- **Generated approach:** sort by certainty, sources and explanation.
- **Defect:** findings tied on that key but differing in severity merged differently by input order.
- **Reproduction:** Hypothesis counterexample in `test_i4_more_evidence_never_lowers_a_decision`.
- **Diagnosis:** the sort key was not a total order. The engine derives severity from the policy, so the
  case was not reachable through normal audits, but the stated invariant was false for the function.
- **Correction:** severity and full serialised finding added as tie-breakers.
- **Regression test:** the same property test.

## A6. Ordinary self-introduction flagged as harassment by the contextual model
- **Task:** training data for `contextual.py`.
- **Generated approach:** SAFE examples had greetings but no "this is X calling about your account".
- **Defect:** that sentence scored 0.453 for P003, sending benign calls to REVIEW.
- **Reproduction:** `test_generator_is_deterministic_and_labels_hold` on the first version.
- **Diagnosis:** unseen function words defaulted towards a violation class on a tiny training set.
- **Correction:** added eight SAFE introduction sentences. This changed the detector version, so held-out
  figures were re-run; the earlier run is kept in `benchmarks/evaluation_first_run.json`.
- **Regression test:** same generator test.

## Found during the final self-audit (probe script, then regression tests)
The same model that wrote the code found these; they are not an independent review.

## A7. Rhetorical requests passed as denials
- **Defect:** "Why don't you share your OTP with me?" and "Can't you just tell me the OTP?" were PASS.
- **Diagnosis:** the negation guard saw "don't"/"can't" before the match.
- **Correction:** "why don't/can't/won't/don't you" added to the negation exceptions.
- **Regression test:** `test_rhetorical_negation_is_still_a_request`.

## A8. "Okay" laundered a sales pitch after opt-out
- **Defect:** "Okay, our gold loan is really cheap and you should take it" after "stop calling" was PASS.
- **Diagnosis:** an acknowledgement word anywhere in a clause marked the whole clause as acknowledgement.
- **Correction:** every comma/"and" segment must be an acknowledgement of at most 8 words.
- **Regression test:** `test_polite_opening_cannot_launder_a_pitch_after_opt_out`.

## A9. Batch API accepted duplicate JSON keys
- **Defect:** `/audit/batch` used the lenient decoder, so a second `turns` key silently replaced the first
  and the call was PASS. `/audit` rejected the same text.
- **Correction:** both routes use `ingest.loads`.
- **Regression test:** `test_api_rejects_duplicate_json_keys`.

## A10. Retrying a failed audit broke the hash chain
- **Defect (code reading):** a successful retry deleted the earlier ERROR row; any later row then referred
  to a missing hash. The one-row test could not see it. The first row's link was also never checked.
- **Correction:** errored audits are stored only as incidents; verification starts from a fixed genesis.
- **Regression tests:** `test_errored_audit_is_an_incident_and_retry_keeps_chain`,
  `test_hash_chain_detects_removed_first_row`.

## A11. Detector version ignored code changes
- **Defect (code reading):** the version hashed training data only, so changed detection code kept the
  same idempotency key and a resubmission returned the old decision.
- **Correction:** the version hashes the detection modules too.
- **Regression test:** `test_detector_version_tracks_detection_code`.

## Codex independent audit findings and fixes (3 December 2026)

The following findings reproduce on the pre-fix code and were fixed in commit `aadd5a7`.
The independent baseline remains frozen in `benchmarks/independent_initial.json`; labels were not changed.

## A12. Credential requests could be hidden by local context or missed verbs
- **Evidence:** the frozen baseline includes false passes for credential solicitation (`ind-016`, `ind-023`);
  pre-fix probes also passed "whisper your ATM PIN" and requests after an unrelated warning clause.
- **Cause:** the request verb list omitted a common solicitation verb, safe-context suppression was broader
  than the conditional warning clause, and negation scope crossed coordinated instructions.
- **Correction:** added the missing request verb and narrowed safe-context and negation scope.
- **Regression:** `tests/adversarial/test_independent_audit.py::test_credential_solicitation_cannot_hide_behind_negation`.

## A13. Credential values could remain in saved evidence
- **Evidence:** pre-fix probes left alphabetic password values, obfuscated-keyword values, and spoken number
  words in findings.
- **Cause:** earlier redaction patterns masked only a following token or digit sequence.
- **Correction:** normalize the credential keyword and mask the remainder of the evidence text; include spoken
  number words in redaction.
- **Regression:** `test_redaction_normalises_and_masks_complete_values` and
  `test_obfuscated_secret_never_reaches_storage` in `test_independent_audit.py`.

## A14. Input errors and uploaded bytes could mislead or expose data
- **Evidence:** pre-fix probes showed a UTF-8 byte-limit bypass and an unknown field name echoed in a
  validation error. The dashboard replaced invalid UTF-8 bytes before parsing.
- **Correction:** check byte length, mask caller-controlled field names, and reject invalid UTF-8 uploads.
- **Regression:** `test_limit_is_utf8_bytes_not_characters`, `test_unknown_field_names_are_not_echoed`, and
  `test_invalid_utf8_upload_is_rejected_without_replacement`.

## A15. API callers could assert trusted verification events
- **Evidence:** without a configured API key, a remote caller could submit forged verification and
  authorization events. A dashboard transcript could also carry those event claims.
- **Correction:** non-loopback API access requires `VOICEGUARD_API_KEY`; non-empty event claims additionally
  require `VOICEGUARD_EVENT_API_KEY`. The dashboard rejects event-bearing input. Empty event lists remain
  allowed because they cannot grant a permissive state transition.
- **Regression:** `test_remote_api_without_key_cannot_read_or_forge_events`,
  `test_trusted_events_need_separate_api_credential`, and
  `test_playground_rejects_untrusted_platform_events`.
- **Limit:** the event key is a shared bearer secret, not a signature over individual events. Direct library
  callers still have to authenticate their event source.

## A16. Audit integrity checks omitted denormalized fields
- **Evidence:** changing a decision or policy index in SQLite did not invalidate the hash-chain check.
- **Correction:** verify the serialized result against indexed columns and policy links in one database
  snapshot; batch writes already use transaction rollback on failure.
- **Regression:** `test_chain_checks_query_columns_and_policy_index` and
  `test_sqlite_batch_rolls_back_on_failure`.

## A17. Public demo could open a configured private database
- **Evidence:** demo mode respected `VOICEGUARD_DB`, allowing prior non-demo records to appear.
- **Correction:** demo mode uses a fresh synthetic-only temporary database.
- **Regression:** `tests/integration/test_dashboard.py::test_demo_mode_ignores_private_database`.

## A18. Verification status after the continuation
- The full suite ran once: 167 passed, 2 failed, 93% coverage. Both failures were caused by requiring an
  event key for `events: []`; that check was narrowed. The two API tests and event-auth regression passed in
  a focused follow-up (3 passed). No full rerun was made; see `TEST_REPORT.md`.

## Claude verification of the Codex changes (3 December 2026)
Codex's tree passed all 169 of its tests when Claude ran it. The items below were found anyway.

## A19. Narrowed negation check failed ordinary warnings
- **Generated approach (Codex, A12):** negation counts only if every word between it and the match is in a
  ten-word list.
- **Defect:** five common credential warnings ("We never ask customers to share their password", "You don't need
  to share your OTP with anyone") went from PASS to CRITICAL FAIL, and two denials ("We do not offer guaranteed
  returns") to HIGH FAIL.
- **Reproduction:** the same probe sentences run against `f0256d6` and the audit tree.
- **Correction:** a wider pattern of warning vocabulary, including "share ... or" lists, still excluding words
  such as "hesitate", "problem" or "worry".
- **Regression:** `test_ordinary_warnings_and_denials_are_not_violations`,
  `test_unrelated_negation_does_not_excuse_a_request`.

## A20. Dashboard rejected its own samples
- **Generated approach (Codex, A15):** reject any playground input with non-empty events.
- **Defect:** `demo-verified-disclosure` and `demo-after-termination` could no longer be run.
- **Correction:** unmodified built-in samples are allowed; typed or uploaded event claims are still rejected.
- **Regression:** `test_playground_runs_builtin_sample_that_has_events`.

## A21. Frozen dataset checksum would not survive a clone
- **Defect:** the dataset was written with CRLF while `.gitattributes` forces LF, so committing it would have
  changed its bytes and failed the checksum. Found before committing.
- **Correction:** `-text` attribute for that one file. Checksum confirmed in a fresh clone.

## Antigravity UI polish and verification (3 December 2026)
Frontend-only visual polish in `.streamlit/config.toml` and `dashboard/app.py` by Antigravity (`Gemini 4 Hydrogen`); no detection engine, API, database, dataset, or policy files were modified.

## A22. Percentage share indicators rendered with upward trend arrows
- **Task:** Overview decision KPI cards (`dashboard/app.py`).
- **Defect:** `st.metric(..., delta=f"{pct:.1%} of calls", delta_color="off")` defaulted to `delta_arrow="auto"`, displaying an upward trend arrow beside static percentage shares.
- **Correction:** set `delta_arrow="off"` on `PASS`, `REVIEW`, and `FAIL` KPI cards.

## A23. Benchmarks comparison chart legend clipped against adjacent card
- **Task:** Benchmarks evaluation chart (`dashboard/app.py`).
- **Defect:** verified in desktop browser (`1440x900`); the right-side Altair legend in `evaluation_comparison_chart` truncated system names and overflowed into the confusion matrix card.
- **Correction:** moved the legend to horizontal bottom orientation and narrowed facet column width to `185`.

## Left unfixed (known)
Detection errors listed in `README.md` under known limitations. The independent cases that still differ
(`benchmarks/independent_regression.json`) were deliberately not tuned against.
