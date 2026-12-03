import logging
import time

from psycopg.types.json import Jsonb

from .bank import insert_version
from .db import db, heartbeat, record_metric
from .exams import INFERENCE_LOCK
from .inference import draft

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("aiuto.worker")


def queue_paused(conn):
    row = conn.execute("SELECT value->'queue_paused' AS paused FROM site_settings WHERE key='computation'").fetchone()
    return bool(row and row["paused"])


def claim(conn):
    if conn.execute("SELECT 1 FROM exams WHERE state='evaluating' LIMIT 1").fetchone():
        return None
    return conn.execute("""UPDATE jobs SET state='running',updated_at=now() WHERE id=(
        SELECT id FROM jobs WHERE state='queued' AND kind='generate' ORDER BY priority DESC,id LIMIT 1
        FOR UPDATE SKIP LOCKED)
        RETURNING *""").fetchone()


def announce(conn):
    """Queue one email per finished or failed job for the person who requested it."""
    from .mail import notify

    rows = conn.execute("""UPDATE jobs SET notified=true WHERE id IN (
        SELECT id FROM jobs WHERE NOT notified AND state IN ('done','failed','canceled') ORDER BY id LIMIT 20
        FOR UPDATE SKIP LOCKED) RETURNING id,kind,state,actor,course_id,error,jsonb_array_length(result) AS items""").fetchall()
    for row in rows:
        if row["state"] == "canceled":
            continue
        course = conn.execute("SELECT title FROM courses WHERE id=%s", (row["course_id"],)).fetchone() if row["course_id"] else None
        what = f"Question generation for {course['title']}" if course else "Avatar generation"
        if row["state"] == "done":
            detail = f"{row['items']} draft(s) are ready for review." if row["kind"] == "generate" else "The avatar is ready."
            notify(conn, row["actor"], f"{what} finished", f"{what} (job {row['id']}) finished. {detail}")
        else:
            notify(conn, row["actor"], f"{what} failed", f"{what} (job {row['id']}) failed: {row['error'] or 'unknown error'}")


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
        if queue_paused(conn):
            return False
        job = claim(conn)
        if not job:
            return False
        payload = prepare(conn, job)
    log.info("job %s generation step %s started", job["id"], len(job["result"]) + 1)
    started = time.perf_counter()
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
            record_metric(conn, "generation_step", (time.perf_counter() - started) * 1000, course_id=job["course_id"],
                          language=payload["language"])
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
            record_metric(conn, "generation_step", (time.perf_counter() - started) * 1000, ok=False,
                          course_id=job["course_id"], language=payload["language"])
            conn.execute("UPDATE jobs SET state='failed',error=%s,updated_at=now() WHERE id=%s AND state='running'",
                         (message, job["id"]))
    return True


def main():
    with db() as owner:
        if not owner.execute("SELECT pg_try_advisory_lock(506794) AS acquired").fetchone()["acquired"]:
            raise SystemExit("Another worker owns the queue")
        owner.commit()
        with db() as conn:
            conn.execute("UPDATE jobs SET state='queued' WHERE state='running' AND kind='generate'")
        beat = 0.0
        while True:
            if time.monotonic() - beat > 10:
                with db() as conn:
                    heartbeat(conn, "worker", paused=queue_paused(conn))
                    announce(conn)
                beat = time.monotonic()
            with db() as conn:
                worked = step(conn)
            if not worked:
                time.sleep(0.35)


if __name__ == "__main__":
    main()
