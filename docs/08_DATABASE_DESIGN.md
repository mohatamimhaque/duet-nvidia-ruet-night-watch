# 08 — Database Design

The PostgreSQL migration at `database/migrations/001_initial_schema.sql` defines the persisted Night Watch state. All application tables use the `bytecity_` prefix.

## Tables

| Table | Purpose |
|---|---|
| `bytecity_sessions` | Per-night configuration, active ruleset, and next sequence |
| `bytecity_accounts` | Per-session account balances and frozen status |
| `bytecity_events` | Processed payloads and stored responses for history/idempotency |
| `bytecity_reservations` | Open and resolved money holds |
| `bytecity_hourly_holds` | Analyst capacity usage by Dhaka clock hour |
| `bytecity_confirmed_fraud_payees` | Payees identified as fraudulent by verdicts |
| `bytecity_gap_waits` | Gap-timeout coordination by session and missing sequence |

## Integrity and Access

- Session IDs scope all event, account, reservation, capacity, fraud-payee, and gap-wait state.
- Composite primary keys prevent duplicate session/account and session/sequence rows.
- Balances and transaction amounts are integer `BIGINT` values.
- `app/database/connection.py` supplies pooled connections and transaction contexts; `app/repositories/night_watch_repo.py` performs parameterized SQL operations.
- `app/engine/event_processor.py` locks the session row while deciding and committing an event turn.

## Setup and Verification

Apply the migration using the repository instructions in `README.md` and `scripts/apply_migrations.py`. `tests/integration/test_db_schema.py` checks table names against a live database; reading the migration alone does not verify the deployed schema.
