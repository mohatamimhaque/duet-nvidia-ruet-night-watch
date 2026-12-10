# 06 — Testing Strategy

## Existing Tests

| Test path | Main coverage |
|---|---|
| `tests/unit/test_rule_compiler.py` | Night 0 rule wording and selected grouping/operator/compiler failures |
| `tests/unit/test_rule_evaluator.py` | Strict types, missing values, selected operators, priority, and stop behavior |
| `tests/unit/test_features.py` | Selected built-in facts, inclusive window boundary, and feature inclusion |
| `tests/edge_cases/test_validation_and_mechanics.py` | Selected validation, gap/idempotency, holds, internal transfer verdict, and freeze cases |
| `tests/integration/test_night0.py` | Night 0 delivery replay and expected response fields |
| `tests/integration/test_event_types.py` | All documented event types, seeded random ledger debits, and a rules update that reads pre-update history |
| `tests/concurrency/test_concurrency.py` | Concurrent withdrawals and available-balance safety |
| `tests/integration/test_db_schema.py` | Presence and naming of application tables |

The integration, concurrency, and schema tests require a reachable PostgreSQL database with the migration applied. Unit tests for compiler, evaluator, and feature functions do not need PostgreSQL.

## Commands

From the project root:

```powershell
python -m pytest -q
uvicorn app.main:app --host 127.0.0.1 --port 8000
python scripts/live_test.py http://127.0.0.1:8000
```

The live regression runner uses the database to clean up its Night 0 session. Do not run it against a shared or production database unless that test data and cleanup are acceptable.

## Coverage Gaps to Address

- The existing suite does not yet systematically submit one valid example of every documented event type.
- The full validation error matrix and all feature definitions do not have one-to-one tests.
- Concurrency coverage is narrower than the challenge's ordering, idempotency, and multi-session requirements.
- A passing local test run does not establish deployment uptime or hidden-test correctness.

## Four Challenge Twists

The test plan should explicitly exercise spoken rules and mid-night updates, concurrent money movement, duplicate/out-of-order/late delivery, and fraud consequences later in the same session. Relevant current cases are listed in [04 — Edge-Case Catalog](./04_EDGE_CASE_CATALOG.md); keep them separate from untested requirements when reporting results.
