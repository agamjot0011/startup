"""Preflight: check that the configured database is reachable, then say exactly what to fix."""
from __future__ import annotations

import socket
import sys
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings, database_url  # noqa: E402

GREEN, RED, YELLOW, DIM, RESET = "\033[92m", "\033[91m", "\033[93m", "\033[2m", "\033[0m"


def main() -> int:
    print("WZDM LiveRecord — database preflight\n")

    secret_url = (ROOT / ".secrets" / "db_url.txt")
    secret_pw = (ROOT / ".secrets" / "db_password.txt")
    print(f"  .secrets/db_url.txt      {'present' if secret_url.exists() else DIM + 'missing' + RESET}")
    print(f"  .secrets/db_password.txt {'present' if secret_pw.exists() else DIM + 'missing' + RESET}")

    try:
        url = database_url()
    except RuntimeError as exc:
        print(f"\n{RED}Not configured.{RESET} {exc}")
        return 2

    parts = urlsplit(url)
    host = parts.hostname or "?"
    port = parts.port or 5432
    user = parts.username or "?"
    masked = f"{parts.scheme}://{user}:***@{host}:{port}{parts.path}"
    print(f"\n  target   {masked}")

    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        v6 = all(i[0] == socket.AF_INET6 for i in infos)
        print(f"  dns      ok — {len(infos)} address(es){' (IPv6 only)' if v6 else ''}")
    except Exception as exc:
        print(f"\n{RED}DNS failed for {host}: {exc}{RESET}")
        print("  That hostname does not exist. Supabase's direct host is IPv6-only;")
        print("  use the 'Session pooler' connection string instead.")
        return 3

    try:
        with psycopg.connect(url, connect_timeout=15) as conn:
            with conn.cursor() as cur:
                cur.execute("select current_database(), current_user, version()")
                db, usr, ver = cur.fetchone()
                print(f"  login    {GREEN}ok{RESET} — database '{db}', user '{usr}'")
                print(f"  server   {ver.split(',')[0]}")
                cur.execute(
                    "select count(*) from information_schema.tables where table_schema = %s",
                    (settings.db_schema,),
                )
                n = cur.fetchone()[0]
                print(f"  schema   '{settings.db_schema}' has {n} table(s)")
        print(f"\n{GREEN}Ready.{RESET} Next: python -m scripts.migrate  &&  python -m scripts.seed")
        return 0
    except Exception as exc:
        msg = str(exc).splitlines()[0]
        print(f"\n{RED}Login failed.{RESET} {msg[:160]}\n")
        low = msg.lower()
        if "password authentication failed" in low:
            print(f"{YELLOW}The host is right — only the password is wrong.{RESET}")
            print("  Fix: Supabase -> Project Settings -> Database -> Reset database password,")
            print("  then paste the new password into backend/.secrets/db_password.txt")
        elif "enofound" in low or "enotfound" in low or "enoidentifier" in low:
            print(f"{YELLOW}The pooler does not host this project in that region.{RESET}")
            print("  Fix: copy the whole 'Session pooler' URI from Supabase")
            print("  (Project Settings -> Database -> Connection string) into")
            print("  backend/.secrets/db_url.txt — it carries the correct region.")
        elif "timeout" in low:
            print(f"{YELLOW}The connection timed out.{RESET} Network egress on that port may be blocked.")
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
