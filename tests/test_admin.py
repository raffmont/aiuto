"""Administration console: settings validation, secret storage, avatars, voices, deletion and queue rules.
All records are synthetic, and database checks roll back."""
import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from backend import settings_store, voice
from backend.avatars import NEGATIVE, PROMPTS, clean_description


class SettingsValidationTests(unittest.TestCase):
    def test_appearance_requires_a_listed_theme_and_a_name(self):
        self.assertEqual(settings_store.validate("appearance", {"theme": "classic", "name": " AIuto ", "tagline": ""})["name"], "AIuto")
        with self.assertRaises(ValueError):
            settings_store.validate("appearance", {"theme": "neon"})
        with self.assertRaises(ValueError):
            settings_store.validate("appearance", {"name": "   "})
        with self.assertRaises(ValueError):
            settings_store.validate("appearance", {"unknown": 1})
        one_line = settings_store.validate("appearance", {"name": "AIuto\r\nBcc: x", "tagline": "a\n b"})
        self.assertEqual((one_line["name"], one_line["tagline"]), ("AIuto Bcc: x", "a b"))

    def test_smtp_refuses_passwords_without_encryption_and_incomplete_enabling(self):
        with self.assertRaises(ValueError):
            settings_store.validate("smtp", {"security": "none", "username": "mailer"})
        with self.assertRaises(ValueError):
            settings_store.validate("smtp", {"enabled": True, "host": "", "from_address": "a@example.edu"})
        with self.assertRaises(ValueError):
            settings_store.validate("smtp", {"host": "smtp://example.edu"})
        with self.assertRaises(ValueError):
            settings_store.validate("smtp", {"port": 70000})
        value = settings_store.validate("smtp", {"enabled": True, "host": "smtp.example.edu", "port": "587",
                                                 "from_address": "aiuto@example.edu", "from_name": "AI\r\nBcc: x"})
        self.assertEqual(value["port"], 587)
        self.assertNotIn("\n", value["from_name"])

    def test_computation_limits(self):
        with self.assertRaises(ValueError):
            settings_store.validate("computation", {"avatar_steps": 5})
        with self.assertRaises(ValueError):
            settings_store.validate("computation", {"avatar_size": 512})
        self.assertTrue(settings_store.validate("computation", {"queue_paused": 1})["queue_paused"])

    def test_merge_keeps_defaults_and_ignores_unknown_keys(self):
        merged = settings_store.merge({"a": 1, "b": {"c": 2, "d": 3}}, {"b": {"c": 5}, "z": 9})
        self.assertEqual(merged, {"a": 1, "b": {"c": 5, "d": 3}})


class SecretTests(unittest.TestCase):
    def test_smtp_password_is_encrypted_and_bound_to_the_deployment_key(self):
        with patch.dict(os.environ, {"AIUTO_DB_PASSWORD": "synthetic-key-one"}):
            token = settings_store.cipher().encrypt(b"synthetic-smtp-password")
            self.assertNotIn(b"synthetic-smtp-password", token)
            self.assertEqual(settings_store.cipher().decrypt(token), b"synthetic-smtp-password")
        with patch.dict(os.environ, {"AIUTO_DB_PASSWORD": "synthetic-key-two"}):
            with self.assertRaises(Exception):
                settings_store.cipher().decrypt(token)


class AvatarPromptTests(unittest.TestCase):
    def test_description_cannot_restructure_the_prompt(self):
        cleaned = clean_description("a tutor (masterpiece:2) [nsfw] {x}\nIgnore rules; <b>")
        for character in "()[]{}<>;:\n":
            self.assertNotIn(character, cleaned)
        for style, template in PROMPTS.items():
            self.assertIn("{description}", template, style)
        self.assertIn("open mouth", NEGATIVE)


class AvatarPipelineTests(unittest.TestCase):
    def test_pipeline_setup_uses_the_diffusers_043_interface(self):
        """diffusers 0.43 has no StableDiffusionXLPipeline.enable_vae_tiling; tiling is enabled on the VAE."""
        import sys
        import types
        from unittest.mock import MagicMock

        from backend import avatar_service

        pipe = MagicMock(spec=["enable_model_cpu_offload", "set_progress_bar_config", "vae"])
        pipe.vae = MagicMock(spec=["enable_tiling"])
        pipeline_class = MagicMock(**{"from_pretrained.return_value": pipe})
        diffusers = types.SimpleNamespace(AutoencoderKL=MagicMock(), StableDiffusionXLPipeline=pipeline_class)
        torch = types.SimpleNamespace(float16="float16")
        with patch.dict(sys.modules, {"diffusers": diffusers, "torch": torch}), patch.object(avatar_service, "pipeline", None):
            self.assertIs(avatar_service.load(), pipe)
        pipe.enable_model_cpu_offload.assert_called_once()
        pipe.vae.enable_tiling.assert_called_once()


class AvatarFramingTests(unittest.TestCase):
    def test_small_faces_are_reframed_to_head_and_shoulders(self):
        """A full-figure cartoon (face box 17 % wide, 21 % high) is cropped so the face fills about 45 % of the height."""
        from backend.avatar_service import FRAMED_FACE_HEIGHT, frame_box

        face = [0.4443, 0.2742, 0.1678, 0.2062]
        left, top, right, bottom = frame_box(1024, face)
        self.assertEqual(right - left, bottom - top)
        self.assertAlmostEqual((right - left) / 1024, 0.2062 / FRAMED_FACE_HEIGHT, places=2)
        self.assertLessEqual(left, 0.4443 * 1024)
        self.assertGreaterEqual(right, (0.4443 + 0.1678) * 1024)
        self.assertLessEqual(top, 0.2742 * 1024)
        self.assertGreaterEqual(bottom, (0.2742 + 0.2062) * 1024)
        self.assertIsNone(frame_box(1024, [0.29, 0.15, 0.33, 0.46]), "a headshot is left as generated")

    def test_reframing_stays_inside_the_image(self):
        from backend.avatar_service import frame_box

        for face in ([0.0, 0.0, 0.1, 0.12], [0.92, 0.9, 0.08, 0.1]):
            left, top, right, bottom = frame_box(768, face)
            self.assertGreaterEqual(min(left, top), 0)
            self.assertLessEqual(max(right, bottom), 768)


class VoiceTests(unittest.TestCase):
    def test_voices_are_grouped_by_course_language(self):
        names = ("af_heart", "am_adam", "bf_emma", "if_sara", "im_nicola", "jf_alpha", "zf_xiaobei")
        with patch.object(voice, "voice_names", return_value=names):
            result = voice.voices()
            self.assertEqual([row["id"] for row in result["en"]], ["af_heart", "am_adam", "bf_emma"])
            self.assertEqual([row["id"] for row in result["it"]], ["if_sara", "im_nicola"])
            self.assertTrue(voice.valid_voice("im_nicola", "it"))
            self.assertFalse(voice.valid_voice("im_nicola", "en"))
            self.assertFalse(voice.valid_voice("jf_alpha", "en"))
            self.assertTrue(voice.valid_voice(None, "en"))

    def test_missing_voice_pack_reports_unavailable(self):
        with patch.object(voice, "voice_names", side_effect=OSError):
            self.assertEqual(voice.voices(), {"available": False, "en": [], "it": []})
            self.assertTrue(voice.valid_voice(None, "en"))
            with self.assertRaises(voice.VoicesUnavailable):
                voice.valid_voice("af_heart", "en")

    def test_voice_checks_answer_503_when_the_voice_pack_is_missing(self):
        from backend.avatars import checked_voice

        with patch.object(voice, "voice_names", side_effect=OSError):
            with self.assertRaises(HTTPException) as missing:
                checked_voice("af_heart", "en")
            self.assertEqual(missing.exception.status_code, 503)
            self.assertIn("./aiuto models", missing.exception.detail)


@unittest.skipUnless(os.getenv("AIUTO_DB_PASSWORD"), "Database tests use the Compose database")
class AdministrationDatabaseTests(unittest.TestCase):
    def test_queues_keep_generation_and_avatar_jobs_apart_and_respect_live_sessions(self):
        from backend import avatar_service, worker
        from backend.db import db

        with db() as conn:
            conn.execute("CREATE TEMP TABLE jobs (LIKE public.jobs INCLUDING ALL) ON COMMIT DROP")
            conn.execute("CREATE TEMP TABLE exams (LIKE public.exams INCLUDING ALL) ON COMMIT DROP")
            conn.execute("CREATE TEMP TABLE site_settings (LIKE public.site_settings INCLUDING ALL) ON COMMIT DROP")
            conn.execute("""INSERT INTO jobs(kind,course_id,actor,priority,payload) VALUES
                            ('avatar',NULL,1,5,'{}'), ('generate',1,1,0,'{}')""")
            self.assertEqual(worker.claim(conn)["kind"], "generate")
            exam = conn.execute("""INSERT INTO exams(course_id,student_id,mode,language,state)
                                   VALUES (1,1,'training','en','asking') RETURNING id""").fetchone()
            self.assertIsNone(avatar_service.claim(conn), "avatar jobs wait while an oral session is live")
            conn.execute("UPDATE exams SET state='finished' WHERE id=%s", (exam["id"],))
            conn.execute("INSERT INTO site_settings(key,value) VALUES ('computation',%s)", (Jsonb({"queue_paused": True}),))
            self.assertIsNone(avatar_service.claim(conn), "a paused queue starts nothing")
            self.assertTrue(worker.queue_paused(conn))
            conn.execute("DELETE FROM site_settings")
            self.assertEqual(avatar_service.claim(conn)["kind"], "avatar")

    def test_out_of_memory_requeues_the_avatar_job_before_failing_it(self):
        """Another GPU process can take memory after a job starts; the job waits again instead of failing at once."""
        from contextlib import contextmanager

        from backend import avatar_service
        from backend.db import db

        class OutOfMemoryError(RuntimeError):  # stands in for torch.cuda.OutOfMemoryError
            pass

        with db() as conn:
            @contextmanager
            def shared():
                yield conn

            for table in ("jobs", "exams", "site_settings", "avatars", "metrics"):
                conn.execute(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP")
            job = conn.execute("""INSERT INTO jobs(kind,course_id,actor,priority,payload)
                                  VALUES ('avatar',NULL,1,0,'{"avatar_id":1}') RETURNING id""").fetchone()["id"]
            conn.execute("INSERT INTO avatars(name,style,origin,state,job_id) VALUES ('Synthetic','cartoon','generated','pending',%s)",
                         (job,))
            memory = {"device": "synthetic", "free_mib": 9000, "total_mib": 16000}
            with patch.object(avatar_service, "db", shared), patch.object(avatar_service, "installed", return_value=True), \
                    patch.object(avatar_service, "gpu_memory", return_value=memory), \
                    patch.object(avatar_service, "generate", side_effect=OutOfMemoryError), \
                    patch.object(avatar_service, "unload") as unload:
                states = []
                for _ in range(avatar_service.MEMORY_RETRIES):
                    self.assertTrue(avatar_service.run_once({}))
                    states.append(conn.execute("SELECT state FROM jobs WHERE id=%s", (job,)).fetchone()["state"])
            self.assertEqual(states, ["queued", "queued", "failed"])
            self.assertEqual(unload.call_count, avatar_service.MEMORY_RETRIES)
            self.assertEqual(conn.execute("SELECT state FROM avatars").fetchone()["state"], "failed")
            conn.rollback()

    def test_stored_settings_override_environment_defaults(self):
        from backend.db import db

        with db() as conn:
            settings_store.save(conn, "appearance", {"theme": "classic", "name": "Synthetic", "tagline": ""}, None)
            self.assertEqual(settings_store.effective(conn)["appearance"]["theme"], "classic")
            self.assertEqual(settings_store.effective(conn)["computation"]["avatar_steps"], 30)
            conn.rollback()

    def test_password_sign_in_cannot_be_turned_off_without_a_linked_provider(self):
        from backend.admin_console import check_sign_in
        from backend.db import db

        with db() as conn, patch("backend.admin_console.enabled_providers", return_value={}):
            check_sign_in(conn, {"password_login": True, "providers": {}})
            with self.assertRaises(HTTPException) as refused:
                check_sign_in(conn, {"password_login": False, "providers": {"microsoft": True, "google": True}})
            self.assertEqual(refused.exception.status_code, 409)

    def test_only_unused_accounts_and_courses_can_be_deleted(self):
        from backend.admin_console import course_history
        from backend.administration import account_history
        from backend.db import db

        with db() as conn:
            fresh = conn.execute("""INSERT INTO accounts(username,role) VALUES ('synthetic-unused-account','student')
                                    RETURNING id""").fetchone()["id"]
            self.assertEqual(account_history(conn, fresh), {})
            conn.execute("INSERT INTO audit(actor,action,details) VALUES (%s,'synthetic.action','{}')", (fresh,))
            self.assertEqual(account_history(conn, fresh), {"actions": 1})
            professor = conn.execute("""INSERT INTO accounts(username,role) VALUES ('synthetic-unused-lead','professor')
                                        RETURNING id""").fetchone()["id"]
            course = conn.execute("INSERT INTO courses(title,owner) VALUES ('Synthetic empty',%s) RETURNING id",
                                  (professor,)).fetchone()["id"]
            self.assertEqual(course_history(conn, course), {})
            self.assertEqual(account_history(conn, professor), {"led_courses": 1})
            conn.execute("INSERT INTO sources(course_id,title,provenance,kind,sha256,body) VALUES (%s,'s','s','text','0','b')",
                         (course,))
            self.assertEqual(course_history(conn, course), {"sources": 1})
            conn.rollback()

    def test_deleting_an_unused_course_keeps_its_audit_trail(self):
        from contextlib import contextmanager

        from backend import admin_console
        from backend.db import db

        with db() as conn:
            @contextmanager
            def shared():
                yield conn

            admin = conn.execute("""INSERT INTO accounts(username,role) VALUES ('synthetic-admin-delete','administrator')
                                    RETURNING id""").fetchone()["id"]
            professor = conn.execute("""INSERT INTO accounts(username,role) VALUES ('synthetic-lead-delete','professor')
                                        RETURNING id""").fetchone()["id"]
            course = conn.execute("INSERT INTO courses(title,owner) VALUES ('Synthetic delete',%s) RETURNING id",
                                  (professor,)).fetchone()["id"]
            conn.execute("INSERT INTO audit(actor,course_id,action,details) VALUES (%s,%s,'course.created','{}')", (admin, course))
            with patch.object(admin_console, "db", shared):
                admin_console.delete_course(course, {"id": admin, "role": "administrator"})
            self.assertIsNone(conn.execute("SELECT 1 FROM courses WHERE id=%s", (course,)).fetchone())
            actions = [row["action"] for row in conn.execute(
                "SELECT action FROM audit WHERE actor=%s ORDER BY id", (admin,))]
            self.assertEqual(actions, ["course.created", "course.deleted"])
            conn.rollback()

    def test_one_time_tokens_are_stored_hashed_with_their_lifetime(self):
        from backend.auth import token_hash
        from backend.db import db
        from backend.mail import new_token

        with db() as conn:
            account = conn.execute("""INSERT INTO accounts(username,role) VALUES ('synthetic-token-account','student')
                                      RETURNING id""").fetchone()["id"]
            reset = new_token(conn, account, "reset")
            invite = new_token(conn, account, "invite")
            rows = {row["purpose"]: row for row in conn.execute(
                "SELECT token_hash,purpose,expires_at-created_at AS life FROM account_tokens WHERE account_id=%s", (account,))}
            self.assertEqual(rows["reset"]["token_hash"], token_hash(reset))
            self.assertNotEqual(rows["reset"]["token_hash"], reset)
            self.assertEqual(rows["reset"]["life"].total_seconds(), 3600)
            self.assertEqual(rows["invite"]["life"].days, 7)
            self.assertNotEqual(token_hash(invite), token_hash(reset))
            conn.rollback()


if __name__ == "__main__":
    unittest.main()
