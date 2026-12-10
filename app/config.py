"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from dotenv import load_dotenv


def _sanitize_pg_url(url: str) -> str:
    """Strip non-libpq query params (e.g. Vercel/Supabase 'supa') from Postgres URL."""
    if not url:
        return url
    parsed = urlparse(url)
    if not parsed.query:
        return url
    allowed = {"sslmode", "connect_timeout", "application_name", "options"}
    filtered = [(k, v) for k, v in parse_qsl(parsed.query) if k in allowed]
    return urlunparse(parsed._replace(query=urlencode(filtered)))


def _load_env_files() -> None:
    root = Path(__file__).resolve().parent.parent
    for name in (".env", "env.local"):
        path = root / name
        if path.exists():
            load_dotenv(path, override=False)


class Settings:
    """Runtime settings for Night Watch."""

    def __init__(self) -> None:
        _load_env_files()
        raw_url = (
            os.getenv("POSTGRES_URL")
            or os.getenv("POSTGRES_URL_NON_POOLING")
            or os.getenv("DATABASE_URL")
            or ""
        )
        self.database_url: str = _sanitize_pg_url(raw_url)
        self.db_pool_min_size: int = int(os.getenv("DB_POOL_MIN_SIZE", "0"))
        self.db_pool_max_size: int = int(os.getenv("DB_POOL_MAX_SIZE", "20"))
        self.log_level: str = os.getenv("LOG_LEVEL", "INFO")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
