# Night Watch Database

All application tables are stored in Supabase PostgreSQL and strictly use the `bytecity_` prefix.

## Applying Migrations

Set `POSTGRES_URL_NON_POOLING` (or `POSTGRES_URL`) in `.env` / `env.local` and run:

```bash
python scripts/apply_migrations.py
```

The migration script is idempotent (`CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`) and verifies that all created tables begin with `bytecity_`.
