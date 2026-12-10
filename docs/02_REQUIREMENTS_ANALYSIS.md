# 02 — Requirements and Implementation

## API Contract

The service exposes `GET /health` and `POST /decide`. Valid events receive HTTP 200 and a JSON response; validation errors use the status and error code specified in Problem Statement §8.4. The complete event, field, response, and error definitions are in the PDFs listed in [01 — Source Documents](./01_DOCUMENT_INVENTORY.md).

## Requirement Map

| Requirement | Implementation | Existing coverage |
|---|---|---|
| Health endpoint and JSON request handling | `app/main.py` | Health check in `tests/integration/test_night0.py`; malformed JSON in `tests/edge_cases/test_validation_and_mechanics.py` |
| Event validation and exact API errors | `app/schemas/events.py` | Selected validation cases; the full error matrix is not covered by the current suite |
| Session state, account balances, event history | `app/repositories/night_watch_repo.py`, `app/engine/decision_engine.py` | Night 0 and selected ledger cases; requires PostgreSQL |
| Sequence ordering, gap timeout, idempotency | `app/engine/event_processor.py` | Selected gap, stale-sequence, duplicate, and payload-mismatch cases; requires PostgreSQL |
| Rule compilation and evaluation | `app/rules/compiler.py`, `app/rules/evaluator.py` | Unit tests for Night 0 wording, selected operators, grouping, and precedence |
| Built-in facts and history features | `app/engine/feature_engine.py` | Selected built-in facts, window boundaries, and inclusion behavior |
| Holds, capacity, freezes, verdicts, and internal transfers | `app/engine/decision_engine.py` | Selected mechanics in `tests/edge_cases/test_validation_and_mechanics.py` |
| Database table naming | `database/migrations/001_initial_schema.sql` | Schema test queries a live PostgreSQL database |
| Concurrent balance updates | Session row locking in `app/engine/event_processor.py` and repository transactions | One concurrent withdrawal test; requires PostgreSQL |

## Interpretation Boundary

Only behavior explicitly specified in the PDFs is normative. If multiple matching rules produce different decisions, `app/rules/evaluator.py` currently uses `DECLINE > HOLD > APPROVE`; the challenge documents do not explicitly define that conflict resolution. Treat it as an implementation choice, not a quoted challenge requirement, and revisit if an official clarification is available.
