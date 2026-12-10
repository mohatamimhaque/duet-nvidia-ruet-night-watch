"""Serverless-compatible PostgreSQL connection pool using psycopg3."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings

_pool: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
    """Return a lazily initialized connection pool."""
    global _pool
    if _pool is None:
        settings = get_settings()
        if not settings.database_url:
            raise RuntimeError("Database URL is not configured.")
        _pool = ConnectionPool(
            conninfo=settings.database_url,
            min_size=settings.db_pool_min_size,
            max_size=settings.db_pool_max_size,
            kwargs={
                "prepare_threshold": None,
                "row_factory": dict_row,
            },
            open=True,
        )
    return _pool


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Yield a pooled connection with automatic transaction management."""
    pool = get_pool()
    with pool.connection() as conn:
        yield conn


@contextmanager
def transaction() -> Iterator[psycopg.Connection]:
    """Yield a pooled connection wrapped in an explicit DB transaction."""
    with get_connection() as conn:
        with conn.transaction():
            yield conn


def close_pool() -> None:
    """Close the global connection pool (useful for shutdown/testing)."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None
