"""Test fixtures.

The suite runs against its own PostgreSQL schema (`liverecord_test` by default),
dropped and rebuilt at the start of every session. That keeps assertions
deterministic across repeated runs and leaves the demo practice untouched.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEST_SCHEMA = os.environ.setdefault("TEST_DB_SCHEMA", "liverecord_test")
os.environ["DB_SCHEMA"] = TEST_SCHEMA

from app.config import database_url  # noqa: E402  (after env is set)
from app.main import app  # noqa: E402
from scripts import seed as seed_script  # noqa: E402

PASSWORD = "LiveRecord!2026"
MIGRATIONS = ROOT / "migrations"


def _reset_schema() -> None:
    """Drop and recreate the scratch schema, then apply every migration."""
    with psycopg.connect(database_url(), autocommit=True, connect_timeout=20) as conn:
        with conn.cursor() as cur:
            # A previous killed run can leave server-side sessions holding locks
            # on this schema, which makes DROP SCHEMA wait forever. Fail fast,
            # clear those sessions, then retry once.
            cur.execute("SET lock_timeout = '8s'")
            try:
                cur.execute(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE')
            except psycopg.errors.LockNotAvailable:
                cur.execute(
                    """
                    SELECT pg_terminate_backend(pid)
                      FROM pg_stat_activity
                     WHERE datname = current_database()
                       AND pid <> pg_backend_pid()
                       AND state LIKE 'idle%%'
                    """
                )
                cur.execute(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE')
            cur.execute("RESET lock_timeout")

    for path in sorted(MIGRATIONS.glob("*.sql")):
        sql = (
            path.read_text(encoding="utf-8")
            .replace("CREATE SCHEMA IF NOT EXISTS liverecord;",
                     f'CREATE SCHEMA IF NOT EXISTS "{TEST_SCHEMA}";')
            .replace("SET search_path TO liverecord, public;",
                     f'SET search_path TO "{TEST_SCHEMA}", public;')
        )
        with psycopg.connect(database_url(), autocommit=True, connect_timeout=20,
                             row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)


@pytest.fixture(scope="session", autouse=True)
def fresh_database():
    _reset_schema()
    seed_script.main()
    yield
    from app import db

    db.close_pool()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def sign_in(client: TestClient, email: str, password: str = PASSWORD) -> TestClient:
    res = client.post("/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    assert res.json()["mfa_required"] is False
    return client


@pytest.fixture()
def doctor(client):
    return sign_in(client, "rohit@wzdm.health")


@pytest.fixture()
def manager(client):
    return sign_in(client, "priya@wzdm.health")


@pytest.fixture()
def assistant(client):
    return sign_in(client, "marcus@wzdm.health")


@pytest.fixture()
def front_desk(client):
    return sign_in(client, "dana@wzdm.health")


@pytest.fixture()
def guardian(client):
    return sign_in(client, "jordan.rowan@example.com")
