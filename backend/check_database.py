"""Read-only PostgreSQL verification. Never starts the API or runs migrations."""
import argparse
import json
import re

import psycopg

from app.config import PROJECT_DIR, settings
from app.seed import CLASS_DISTRIBUTION, SEED_FILE


def seed_ids():
    data = json.loads(SEED_FILE.read_text())
    classes = {c["id"]: c for c in data["classes"]}
    for cid, total, _ in CLASS_DISTRIBUTION:
        for s in data["students"]:
            if all(s[k] == classes[cid][k] for k in ("semester", "division")):
                for n in range(1, total + 1):
                    yield f"rec-sess-{cid}-{n}-{s['id']}"


def check(seed):
    if not settings.database_url:
        raise SystemExit("Set DATABASE_URL securely to check PostgreSQL.")
    ddl = (PROJECT_DIR / "supabase/schema.sql").read_text()
    required = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", ddl, re.I))
    with psycopg.connect(settings.database_url, connect_timeout=10) as db:
        db.read_only = True
        db.execute("SET LOCAL statement_timeout = '15s'")
        found = {r[0] for r in db.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
        if required - found:
            raise SystemExit("Missing tables: " + ", ".join(sorted(required - found)))
        print(f"Confirmed {len(required)} tables")
        print("Attendance records:", db.execute("SELECT count(*) FROM public.records").fetchone()[0])
        if seed:
            ids = list(seed_ids())
            count = db.execute("SELECT count(*) FROM public.records WHERE id = ANY(%s)", (ids,)).fetchone()[0]
            print(f"Demo records: {count}/{len(ids)}")
            if count != len(ids):
                raise SystemExit("Demo seed incomplete")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", action="store_true", help="Also verify expected demo attendance IDs")
    try:
        check(parser.parse_args().seed)
    except psycopg.Error as exc:
        raise SystemExit(f"Database check failed ({type(exc).__name__})") from None
