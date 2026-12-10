# 05 — Implementation Status

This is a status inventory of the current code, not a claim that every challenge requirement has been verified or completed.

| Area | Current implementation | Follow-up |
|---|---|---|
| HTTP API | FastAPI routes in `app/main.py`; Vercel entry in `api/index.py` | Verify locally and against the deployed environment |
| Validation | Event-specific checks in `app/schemas/events.py` | Expand tests to cover every documented error and event schema |
| Persistence | PostgreSQL schema and repository operations | Run integration tests against a configured database |
| Ordering/idempotency | Session-locked processing and gap-wait coordination | Exercise concurrent duplicates and multi-gap/late-delivery cases |
| Rule engine | Deterministic English compiler and strict AST evaluator | Broaden phrase and supported-feature tests; confirm unspecified interpretations |
| Facts/features | History-based feature calculation in `app/engine/feature_engine.py` | Test every feature against the keyword-table definition |
| Bank mechanics | Decision pipeline, balances, holds, verdicts, and freeze handling | Add systematic event-type and ledger regression cases |
| Documentation | Challenge docs summarized under `docs/` | Keep this status synchronized with verified code and tests |

## Validation Order

1. Run unit tests for compiler, evaluator, and features.
2. Run the Night 0 regression and edge-case tests with PostgreSQL configured.
3. Exercise every event type, including validation failures and stateful interactions.
4. Run concurrency tests and confirm response times remain within the challenge limit.
5. Verify `/health` and `/decide` in the deployment environment.

Do not mark an item complete solely because its module exists; completion requires behavior to be tested against the source documents.
