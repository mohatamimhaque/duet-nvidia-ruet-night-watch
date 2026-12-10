# 04 — Edge-Case Catalog

This catalog summarizes cases required by the challenge documents. A listed requirement is not necessarily covered by an automated test; see [06 — Testing](./06_TESTING_STRATEGY.md).

## Request and Ordering

- Invalid JSON or a non-object JSON body returns `400 MALFORMED_JSON`.
- Missing/null required fields return `400 MISSING_FIELD`; invalid types or values return `400 INVALID_FIELD`.
- Unknown event types, sessions, and accounts use their specified error codes.
- An invalid `400` event changes no state and does not consume its sequence number.
- An identical duplicate returns its original status and body; a different payload for an already-used sequence returns `409 PAYLOAD_MISMATCH`.
- A late sequence whose turn was skipped returns `409 STALE_SEQ`.
- Events ahead of the next sequence wait for the configured gap timeout; sequence order and the documented timeout behavior must be respected.

## Rule Semantics

- Rules are evaluated by ascending priority, then ascending rule ID; disabled rules are skipped.
- Missing/null facts and type mismatches make every operator except `is_missing` false. Boolean values are not numbers.
- Empty `all`, `any`, `in`, `not_in`, and `contains_any` follow the explicit truth behavior in Rule Language §1.3–1.4.
- `contains_any` uses Unicode NFC normalization and lowercase matching.
- Feature windows include both endpoints. Whether the current event counts is feature-specific; “minutes since” is rounded down.
- A feature can use previously processed valid, non-duplicate events, including events before the current ruleset update.
- An unrecognized but otherwise valid rule text may produce `422 COMPILATION_FAILED` on `SESSION_START` or `RULES_UPDATE`, with the sequence-turn behavior specified in Rule Language §1.8.

## Money and Session State

- Money-in (`SALARY_CREDIT`, `REMITTANCE_IN`) is credited even when the account is frozen and bypasses rules.
- Money-out checks frozen status and available funds before evaluating rules. An exact-balance debit is permitted.
- An approved debit reduces available balance; a hold reserves it; a decline does not debit it.
- Only final holds consume capacity, grouped by the Dhaka clock hour of the event. Capacity does not return after a verdict.
- A verdict changes funds only for an unresolved hold. A `LEGIT` verdict on a held internal transfer credits its receiving account; a `FRAUD` verdict on a transfer marks its payee as confirmed fraud.
- A freeze lasts for the night, blocks later money-out events, and does not block incoming money.
- Session balances, history, rules, holds, and freezes are isolated by `session_id`.

## Delivery Limits

The challenge specifies an 8-second per-request timeout, a 1500 ms gap timeout in its test nights, and out-of-order-wave staggering of at most 100 ms. Keep these limits in view when testing concurrency and ordering.

## Four Challenge Twists

| Twist | Important behavior | Current automated evidence |
|---|---|---|
| Spoken, changing rules | Compile each ruleset update and let its new features read the full earlier event history | Compiler unit tests; `test_rules_update_can_read_history_from_before_update`; Night 0 ruleset update |
| Real money | Serialize same-account debits and preserve available-balance invariants | Concurrent withdrawal test and seeded random debit test |
| Messy delivery | Order out-of-order events, return stable duplicate answers, reject mismatches, and expire missing slots | Night 0 out-of-order wave and edge-case gap/idempotency test |
| Consequential mistakes | Carry confirmed-fraud payees and freezes forward to later events in the same night | All-event integration case: verdict followed by another transfer to the same payee |
