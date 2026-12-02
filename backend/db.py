import os
from contextlib import contextmanager
from pathlib import Path

from psycopg import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


@contextmanager
def db():
    with connect(
        host=os.getenv("PGHOST", "db"),
        dbname=os.getenv("PGDATABASE", "aiuto"),
        user=os.getenv("PGUSER", "aiuto"),
        password=os.environ["AIUTO_DB_PASSWORD"],
        connect_timeout=5,
        row_factory=dict_row,
    ) as conn:
        yield conn


def audit(conn, actor, course, action, **details):
    conn.execute(
        "INSERT INTO audit(actor,course_id,action,details) VALUES (%s,%s,%s,%s)",
        (actor, course, action, Jsonb(details)),
    )


def migrate():
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(506792)")
        conn.execute("CREATE TABLE IF NOT EXISTS migrations (version integer PRIMARY KEY)")
        applied = {row["version"] for row in conn.execute("SELECT version FROM migrations")}
        for path in sorted(Path("migrations").glob("*.sql")):
            if int(path.stem) not in applied:
                conn.execute(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    migrate()
