# 03 — System Architecture

## Runtime Flow

1. FastAPI in `app/main.py` accepts `/health` and `/decide`.
2. `/decide` parses JSON, then delegates request validation and event handling to `app/engine/event_processor.py`.
3. The processor uses PostgreSQL transactions and session-row locks to serialize state changes, order events, and preserve idempotent responses.
4. `app/engine/decision_engine.py` applies event-specific behavior, builds rule facts, and updates account, hold, and freeze state through `app/repositories/night_watch_repo.py`.
5. `app/rules/compiler.py` compiles the supported English rule forms; `app/rules/evaluator.py` evaluates the resulting AST; `app/engine/feature_engine.py` computes requested facts and history features.

## Components

| Path | Responsibility |
|---|---|
| `app/main.py` | FastAPI endpoints and HTTP error mapping |
| `app/config.py` | Environment and dotenv configuration |
| `app/database/connection.py` | Lazy PostgreSQL connection pool and transaction helpers |
| `app/schemas/events.py` | Request validation |
| `app/engine/event_processor.py` | Session start, ordering, gap waiting, idempotency, and event orchestration |
| `app/engine/decision_engine.py` | Rule invocation and bank decision/ledger pipeline |
| `app/engine/feature_engine.py` | Event facts, built-in facts, and history features |
| `app/rules/compiler.py` | English rule text to compiled rule representation |
| `app/rules/evaluator.py` | Rule conditions, operators, ordering, and outcomes |
| `app/rules/keywords.py` | Event, money, fact, feature, and outcome registries |
| `app/repositories/night_watch_repo.py` | Parameterized persistence operations |
| `database/migrations/001_initial_schema.sql` | PostgreSQL schema |
| `api/index.py`, `vercel.json` | Vercel ASGI entry point and routing |

## State and Configuration

PostgreSQL is required for `/decide`; the application does not provide an in-memory persistence fallback. Configure `POSTGRES_URL` or a supported database URL before running database-backed tests or the API. The connection pool is initialized lazily.

The implemented service uses the database schema and modules present in this repository. Do not assume modules or features not listed above are implemented.
