"""Application configuration. Reads backend/.env once at import time."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# An explicitly exported DATABASE_URL is an operator override and wins over .env
# and over .secrets/db_url.txt (useful for pointing the test suite elsewhere).
_ENV_DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env(BASE_DIR / ".env")
# Supabase's direct host is IPv6-only on some networks; prefer the session pooler
# when it is configured, and fall back to the direct host otherwise.


def _secret_file(name: str) -> str:
    """Optional local secret file (backend/.secrets/<name>), one value per file."""
    path = BASE_DIR / ".secrets" / name
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return ""


class Settings:
    app_name: str = os.getenv("APP_NAME", "WZDM LiveRecord")
    env: str = os.getenv("APP_ENV", "development")
    debug: bool = os.getenv("DEBUG", "false").lower() in {"1", "true", "yes"}

    database_url: str = os.getenv("DATABASE_URL", "").strip()
    db_password: str = os.getenv("SUPABASE_DB_PASSWORD", "").strip()
    db_pooler: str = os.getenv("SUPABASE_DB_POOLER", "").strip()
    db_schema: str = os.getenv("DB_SCHEMA", "liverecord")

    secret_key: str = os.getenv("APP_SECRET", "dev-only-change-me-3f8a1c9b7e2d")
    session_hours: int = int(os.getenv("SESSION_HOURS", "12"))
    idle_minutes: int = int(os.getenv("SESSION_IDLE_MINUTES", "60"))

    supabase_url: str = os.getenv("SUPABASE_URL", "").strip()
    supabase_anon_key: str = os.getenv("SUPABASE_ANON_KEY", "").strip()
    supabase_service_key: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()

    frontend_origin: str = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")
    cookie_secure: bool = os.getenv("COOKIE_SECURE", "false").lower() in {"1", "true", "yes"}
    seed_demo: bool = os.getenv("SEED_DEMO", "true").lower() in {"1", "true", "yes"}


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def database_url() -> str:
    """Resolved Postgres URL, with the schema pinned via search_path at connect time.

    Resolution order (first one that is set wins):
      0. An exported DATABASE_URL environment variable (operator override).
      1. backend/.secrets/db_url.txt  — a full connection string, password included.
         This is the recommended path: paste the "Session pooler" URI from
         Supabase (Project Settings -> Database -> Connection string).
      2. SUPABASE_DB_POOLER / DATABASE_URL from .env, with the password taken
         from SUPABASE_DB_PASSWORD or backend/.secrets/db_password.txt and
         substituted for the literal '***' placeholder.
    """
    from urllib.parse import quote

    if _ENV_DATABASE_URL:
        return _ENV_DATABASE_URL

    full = _secret_file("db_url.txt")
    if full:
        return full

    url = settings.database_url
    if not url:
        raise RuntimeError(
            "No database configured. Paste the Supabase connection string into "
            "backend/.secrets/db_url.txt (Project Settings -> Database -> Connection string)."
        )
    if "***" in url:
        password = settings.db_password or _secret_file("db_password.txt")
        if not password:
            raise RuntimeError(
                "No database password: paste the Supabase database password into "
                "backend/.secrets/db_password.txt, or paste the whole connection "
                "string (password included) into backend/.secrets/db_url.txt."
            )
        url = url.replace("***", quote(password, safe=""))
    if settings.db_pooler:
        pooler = settings.db_pooler
        if "***" in pooler:
            pooler = pooler.replace("***", quote(settings.db_password or _secret_file("db_password.txt"), safe=""))
        url = pooler
    return url
