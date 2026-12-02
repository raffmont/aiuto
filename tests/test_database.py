import os
import unittest

from psycopg.errors import RaiseException

from backend.db import db
from backend.worker import claim


@unittest.skipUnless(os.getenv("AIUTO_DB_PASSWORD"), "Database tests use the Compose database")
class DatabaseTests(unittest.TestCase):
    def test_queue_prefers_live_evaluation_and_skips_canceled_jobs(self):
        with db() as conn:
            conn.execute("CREATE TEMP TABLE jobs (LIKE public.jobs INCLUDING ALL) ON COMMIT DROP")
            conn.execute("CREATE TEMP TABLE exams (LIKE public.exams INCLUDING ALL) ON COMMIT DROP")
            conn.execute("""INSERT INTO jobs(kind,course_id,actor,priority,state,payload) VALUES
                            ('generate',1,1,1,'queued','{}'), ('generate',1,1,2,'queued','{}'),
                            ('generate',1,1,3,'canceled','{}')""")
            exam = conn.execute("""INSERT INTO exams(course_id,student_id,mode,language,state)
                                   VALUES (1,1,'training','en','evaluating') RETURNING id""").fetchone()
            self.assertIsNone(claim(conn))
            conn.execute("UPDATE exams SET state='next' WHERE id=%s", (exam["id"],))
            self.assertEqual(claim(conn)["priority"], 2)
            self.assertEqual(claim(conn)["priority"], 1)
            self.assertIsNone(claim(conn))

    def test_published_version_is_immutable(self):
        with db() as conn:
            publication = conn.execute("SELECT version_id FROM publications ORDER BY version_id LIMIT 1").fetchone()
            if publication is None:
                self.skipTest("Run ./aiuto seed for the synthetic publication fixture")
            with self.assertRaises(RaiseException), conn.transaction():
                conn.execute("UPDATE versions SET item='{}' WHERE id=%s", (publication["version_id"],))
            with self.assertRaises(RaiseException), conn.transaction():
                conn.execute("UPDATE versions SET status='rejected' WHERE id=%s", (publication["version_id"],))

    def test_retirement_preserves_existing_exam_selection(self):
        with db() as conn:
            item = conn.execute("""SELECT p.version_id,p.course_id,e.student_id FROM publications p
                JOIN versions v ON v.id=p.version_id JOIN enrollments e ON e.course_id=p.course_id
                WHERE p.retired_at IS NULL AND (v.item->>'kind')='oral' ORDER BY p.version_id LIMIT 1""").fetchone()
            if item is None:
                self.skipTest("Run ./aiuto seed for the synthetic oral publication fixture")
            exam = conn.execute("""INSERT INTO exams(course_id,student_id,mode,language,state)
                VALUES (%s,%s,'training','en','finished') RETURNING id""", (item["course_id"], item["student_id"])).fetchone()
            conn.execute("INSERT INTO exam_questions VALUES (%s,0,%s)", (exam["id"], item["version_id"]))
            conn.execute("UPDATE publications SET retired_at=now() WHERE version_id=%s", (item["version_id"],))
            self.assertIsNone(conn.execute("SELECT 1 FROM publications WHERE version_id=%s AND retired_at IS NULL",
                                           (item["version_id"],)).fetchone())
            pinned = conn.execute("SELECT version_id FROM exam_questions WHERE exam_id=%s", (exam["id"],)).fetchone()
            self.assertEqual(pinned["version_id"], item["version_id"])
            conn.rollback()
