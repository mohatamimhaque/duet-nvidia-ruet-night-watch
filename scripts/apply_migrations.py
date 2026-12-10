"""Apply SQL migrations to Supabase PostgreSQL and verify bytecity_ table prefix."""

from __future__ import annotations

import os
from pathlib import Path
import psycopg
from dotenv import load_dotenv


def get_database_url() -> str:
    root = Path(__file__).resolve().parent.parent
    for env_name in (".env", "env.local"):
        env_path = root / env_name
        if env_path.exists():
            load_dotenv(env_path, override=False)

    url = (
        os.getenv("POSTGRES_URL_NON_POOLING")
        or os.getenv("POSTGRES_URL")
        or os.getenv("DATABASE_URL")
    )
    if not url:
        raise RuntimeError("No POSTGRES_URL_NON_POOLING, POSTGRES_URL, or DATABASE_URL found.")
    return url


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    migrations_dir = root / "database" / "migrations"
    migration_files = sorted(migrations_dir.glob("*.sql"))
    if not migration_files:
        raise RuntimeError(f"No migration files found in {migrations_dir}")

    url = get_database_url()
    with psycopg.connect(url, autocommit=True) as conn:
        with conn.cursor() as cur:
            for path in migration_files:
                sql = path.read_text(encoding="utf-8")
                cur.execute(sql)
                print(f"Applied migration: {path.name}")

            cur.execute(
                """
                SELECT tablename
                FROM pg_tables
                WHERE schemaname = 'public'
                ORDER BY tablename
                """
            )
            tables = [row[0] for row in cur.fetchall()]
            print("Public tables:", tables)
            bytecity_tables = [t for t in tables if t.startswith("bytecity_")]
            print(f"Verified {len(bytecity_tables)} bytecity_* tables.")


if __name__ == "__main__":
    main()
