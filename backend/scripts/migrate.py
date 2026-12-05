"""Apply the schema migration to the configured Postgres database."""
from __future__ import annotations

import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import database_url, settings  # noqa: E402

MIGRATIONS = ROOT / "migrations"


def main() -> int:
    try:
        url = database_url()
    except RuntimeError as exc:
        print(f"[migrate] blocked: {exc}")
        return 2

    files = sorted(MIGRATIONS.glob("*.sql"))
    print(f"[migrate] target schema: {settings.db_schema}; {len(files)} migration file(s)")
    with psycopg.connect(url, row_factory=dict_row, connect_timeout=20) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version()")
            print("[migrate] connected:", cur.fetchone()["version"].split(",")[0])
        for path in files:
            sql = path.read_text(encoding="utf-8")
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(sql)
            print(f"[migrate] applied {path.name}")
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT count(*) AS n FROM information_schema.tables
                 WHERE table_schema = %s
                """,
                (settings.db_schema,),
            )
            print(f"[migrate] tables in schema: {cur.fetchone()['n']}")
    db.close_pool()
    print("[migrate] done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
