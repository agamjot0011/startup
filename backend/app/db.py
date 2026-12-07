"""PostgreSQL access layer (Supabase) with a small, explicit query helper."""
from __future__ import annotations

import contextlib
import json
import os
import time
from typing import Any, Iterable, Sequence

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import database_url, settings

_pool: ConnectionPool | None = None


def _conninfo() -> str:
    """Resolved connection string with the project schema pinned.

    search_path travels in the startup options so each connection is ready to
    use without an extra SET round trip.
    """
    from psycopg.conninfo import make_conninfo

    base = database_url()
    schema = settings.db_schema
    try:
        return make_conninfo(base, options=f"-c search_path={schema},public")
    except Exception:
        return base


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            conninfo=_conninfo(),
            min_size=1,
            # Supabase's session pooler caps the number of concurrent clients
            # (~15 by default). Stay well under it: exceeding the cap makes
            # new connections wait server-side instead of erroring.
            max_size=int(os.getenv("DB_POOL_MAX", "4")),
            kwargs={"row_factory": dict_row, "autocommit": False, "prepare_threshold": None},
            open=True,
            # Wait for a free connection, but not forever.
            timeout=25,
            max_idle=120,
        )
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextlib.contextmanager
def connect():
    """Yield a connection with the project schema on the search_path.

    The search_path is set once in the connection options rather than with a
    SET statement per borrow: against a remote database a round trip costs
    hundreds of milliseconds, and this removes one from every query.
    """
    with pool().connection() as conn:
        yield conn


def _retry(fn, attempts: int = 3):
    """Run a query, retrying when a remote pooler drops an idle connection.

    Supabase's pooler closes connections that sit idle, and it also closes
    them mid-transaction under load. Both surface as OperationalError with no
    server-side effect, so retrying once or twice is safe for the read-mostly
    statements this helper wraps. Write paths stay inside a transaction and
    are retried only when the failure happened before any row was returned.
    """
    delay = 0.35
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return fn()
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            last = exc
            if attempt == attempts - 1:
                break
            # A broken pooled connection must not be reused.
            close_pool()
            time.sleep(delay * (attempt + 1))
    raise last  # type: ignore[misc]


def fetch_all(sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
    def run():
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params or ())
                return cur.fetchall()

    return _retry(run)


def fetch_one(sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
    def run():
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params or ())
                return cur.fetchone()

    return _retry(run)


def fetch_value(sql: str, params: Sequence[Any] | None = None) -> Any:
    row = fetch_one(sql, params)
    if row is None:
        return None
    return next(iter(row.values()))


def execute(sql: str, params: Sequence[Any] | None = None) -> int:
    def run():
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params or ())
                return cur.rowcount

    return _retry(run)


def insert(sql: str, params: Sequence[Any] | None = None) -> dict[str, Any]:
    """Run an INSERT ... RETURNING * and return the row."""
    def run():
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params or ())
                row = cur.fetchone()
                if row is None:
                    raise RuntimeError("insert returned no row")
                return row

    return _retry(run)


@contextlib.contextmanager
def transaction():
    """Multi-statement transaction. Yields a cursor."""
    with connect() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                yield cur


def as_json(value: Any) -> Any:
    """psycopg returns jsonb as Python objects; keep dict/list passthrough."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


# ------------------------------------------------------------------ time
_now_cache: tuple[float, Any] | None = None


def now():
    """Current time as reported by the database, not by this machine.

    Everything time-sensitive (sessions, deadlines, ledger timestamps) is
    anchored to the database clock so a misconfigured host clock cannot
    expire sessions early, hide today's appointments, or write events dated
    in the future. The reading is cached for 30 seconds and advanced with a
    monotonic timer, so at most one extra query every half minute.
    """
    global _now_cache
    from datetime import datetime, timedelta, timezone

    monotonic = time.monotonic()
    if _now_cache is not None:
        measured_at, measured_value = _now_cache
        if monotonic - measured_at < 30:
            return measured_value + timedelta(seconds=monotonic - measured_at)

    value = fetch_value("SELECT now()")
    if value is None:
        value = datetime.now(timezone.utc)
    _now_cache = (monotonic, value)
    return value


def invalidate_now_cache() -> None:
    global _now_cache
    _now_cache = None


def placeholders(values: Iterable[Any]) -> str:
    return ", ".join(["%s"] * len(list(values)))
