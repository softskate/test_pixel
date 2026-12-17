"""Apply ordered, forward-only SQL migrations in one PostgreSQL transaction."""

import os
from hashlib import sha256
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


def migrate(database_url: str) -> None:
    with psycopg.connect(database_url) as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtext('wallet:migrations'))")
        db.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename text PRIMARY KEY,
                checksum text NOT NULL
            )
        """)
        applied = dict(db.execute("SELECT filename, checksum FROM schema_migrations"))
        for path in sorted(MIGRATIONS.glob("*.sql")):
            script = path.read_bytes()
            checksum = sha256(script).hexdigest()
            if path.name in applied:
                if applied[path.name] != checksum:
                    raise RuntimeError(f"Applied migration has changed: {path.name}")
                continue
            db.execute(script.decode("utf-8"))
            db.execute("INSERT INTO schema_migrations VALUES (%s, %s)", (path.name, checksum))
            print(f"Applied {path.name}")


if __name__ == "__main__":
    migrate(os.environ["DATABASE_URL"])
