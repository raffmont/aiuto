import logging
import time

from psycopg.types.json import Jsonb

from .bank import insert_version
from .db import db
from .exams import INFERENCE_LOCK
from .inference import draft

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("aiuto.worker")


def claim(conn):
    if conn.execute("SELECT 1 FROM exams WHERE state='evaluating' LIMIT 1").fetchone():
        return None
    return conn.execute("""UPDATE jobs SET state='running',updated_at=now() WHERE id=(
        SELECT id FROM jobs WHERE state='queued' ORDER BY priority DESC,id LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING *""").fetchone()


def prepare(conn, job):
    data = job["payload"]
    sources = conn.execute("""SELECT s.id,s.title,left(s.body,1600) AS text FROM objective_sources m
        JOIN sources s ON s.id=m.source_id WHERE m.course_id=%s AND m.objective_id=%s
        AND NOT s.scope_only ORDER BY s.id LIMIT 4""", (job["course_id"], data["objective_id"])).fetchall()
    objective = conn.execute("SELECT description FROM objectives WHERE id=%s", (data["objective_id"],)).fetchone()
    previous = conn.execute("""SELECT left(item->>'prompt',255) AS prompt FROM versions WHERE objective_id=%s
        ORDER BY id DESC LIMIT 10""", (data["objective_id"],)).fetchall()
    return {"language": data["language"], "difficulty": data["difficulty"], "objective": objective["description"],
            "kind": data["kinds"][len(job["result"])], "sources": sources,
            "avoid_prompts": [row["prompt"] for row in previous]}


def step(lock):
    if not lock.execute("SELECT pg_try_advisory_xact_lock(%s) AS locked", (INFERENCE_LOCK,)).fetchone()["locked"]:
        return False
    with db() as conn:
        job = claim(conn)
        if not job:
            return False
        payload = prepare(conn, job)
    log.info("job %s generation step %s started", job["id"], len(job["result"]) + 1)
    try:
        for attempt in range(2):
            try:
                item, review = draft(payload)
                break
            except ValueError:
                if attempt:
                    raise
        with db() as conn:
            current = conn.execute("SELECT state FROM jobs WHERE id=%s FOR UPDATE", (job["id"],)).fetchone()
            if current["state"] != "running":
                return True
            row = insert_version(conn, job["actor"], job["course_id"], item, job["payload"]["objective_id"], flags=review)
            result = [*job["result"], row["id"]]
            state = "done" if len(result) == len(job["payload"]["kinds"]) else "queued"
            conn.execute("UPDATE jobs SET state=%s,result=%s,updated_at=now() WHERE id=%s",
                         (state, Jsonb(result), job["id"]))
            log.info("job %s %s with %s items", job["id"], state, len(result))
    except Exception as exc:
        message = str(exc).splitlines()[0][:300] if isinstance(exc, ValueError) else type(exc).__name__
        log.warning("job %s failed: %s", job["id"], message)
        with db() as conn:
            conn.execute("UPDATE jobs SET state='failed',error=%s,updated_at=now() WHERE id=%s AND state='running'",
                         (message, job["id"]))
    return True


def main():
    with db() as owner:
        if not owner.execute("SELECT pg_try_advisory_lock(506794) AS acquired").fetchone()["acquired"]:
            raise SystemExit("Another worker owns the queue")
        owner.commit()
        with db() as conn:
            conn.execute("UPDATE jobs SET state='queued' WHERE state='running'")
        while True:
            with db() as conn:
                worked = step(conn)
            if not worked:
                time.sleep(0.35)


if __name__ == "__main__":
    main()
