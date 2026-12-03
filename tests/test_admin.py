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

    def test_redraw_pipeline_keeps_the_shared_modules_in_float16(self):
        """from_pipe defaults to float32 and casts the shared SDXL modules, which ran out of GPU memory."""
        import sys
        import types
        from unittest.mock import MagicMock

        from backend import avatar_service

        img2img_class = MagicMock()
        diffusers = types.SimpleNamespace(StableDiffusionXLImg2ImgPipeline=img2img_class)
        torch = types.SimpleNamespace(float16="float16")
        base = MagicMock()
        with patch.dict(sys.modules, {"diffusers": diffusers, "torch": torch}), patch.object(avatar_service, "img2img", None), \
                patch.object(avatar_service, "load", return_value=base):
            avatar_service.restyler()
        img2img_class.from_pipe.assert_called_once_with(base, torch_dtype="float16")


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


class UploadedPictureTests(unittest.TestCase):
    def test_portrait_crop_frames_the_face_inside_the_picture(self):
        """A 3000x2000 photo with a 300-pixel face is cropped to a square in which the face fills 45 % of the height."""
        from backend.avatar_service import FRAMED_FACE_HEIGHT, portrait_box

        left, top, right, bottom = portrait_box(3000, 2000, (1400, 500, 240, 300))
        self.assertEqual(right - left, bottom - top)
        self.assertAlmostEqual(300 / (bottom - top), FRAMED_FACE_HEIGHT, places=2)
        self.assertTrue(left <= 1400 and right >= 1640 and top <= 500 and bottom >= 800)
        for width, height, face in ((800, 1200, (10, 5, 500, 700)), (640, 480, (560, 380, 70, 90))):
            left, top, right, bottom = portrait_box(width, height, face)
            self.assertEqual(right - left, bottom - top)
            self.assertTrue(left >= 0 and top >= 0 and right <= width and bottom <= height, (width, height, face))

    def test_only_jpeg_png_and_webp_are_accepted(self):
        from backend.avatars import picture_kind

        self.assertEqual(picture_kind(b"\xff\xd8\xff\xe0" + bytes(20)), "jpeg")
        self.assertEqual(picture_kind(b"\x89PNG\r\n\x1a\n" + bytes(20)), "png")
        self.assertEqual(picture_kind(b"RIFF\x10\x00\x00\x00WEBPVP8 "), "webp")
        for other in (b"GIF89a" + bytes(10), b"<svg xmlns=", b"%PDF-1.7"):
            self.assertIsNone(picture_kind(other))

    def test_students_are_told_how_a_portrait_was_made(self):
        from backend.avatars import avatar_label

        self.assertEqual(avatar_label("generated", {}), "generated")
        self.assertEqual(avatar_label("uploaded", {"redrawn": True}), "generated")
        self.assertEqual(avatar_label("uploaded", {"redrawn": False}), "animated")
        self.assertIsNone(avatar_label("procedural", {"palette": "teal"}))

    def test_upload_without_consent_is_refused_before_storing_anything(self):
        import io

        from backend.avatars import upload_avatar

        class Upload:
            size, file = 10, io.BytesIO(b"\xff\xd8\xff" + bytes(7))

        with patch("backend.avatars.db", side_effect=AssertionError("no database access")):
            with self.assertRaises(HTTPException) as refused:
                upload_avatar({"id": 1, "role": "administrator", "username": "synthetic"}, Upload(), name="Synthetic",
                              style="photorealistic", redraw=False, description="", subject="", consent=False)
        self.assertEqual(refused.exception.status_code, 422)


class CustomVoiceTests(unittest.TestCase):
    def test_custom_voice_references_are_parsed_strictly(self):
        self.assertEqual(voice.custom_id("custom:12"), 12)
        for other in ("af_heart", "custom:", "custom:0", "custom:12; drop", "custom:-1", None):
            self.assertIsNone(voice.custom_id(other), other)

    def test_silence_is_trimmed_from_speech_samples(self):
        """Synthetic sample: 2 s of a modulated tone between 3 s of silence and low noise; about 2 s remain."""
        import numpy as np

        rate = voice.CONVERTER_RATE
        rng = np.random.default_rng(1)
        time_axis = np.arange(2 * rate) / rate
        tone = 0.3 * np.sin(2 * np.pi * 180 * time_axis) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * time_axis))
        quiet = 0.0005 * rng.standard_normal(3 * rate)
        kept, seconds = voice.voiced(np.concatenate([quiet, tone, quiet]).astype(np.float32))
        self.assertGreater(seconds, 1.9)
        self.assertLess(seconds, 2.5)
        self.assertEqual(len(kept), round(seconds * rate))

    def test_resampling_keeps_the_duration(self):
        import numpy as np

        samples = np.sin(np.arange(24000) / 10).astype(np.float32)
        converted = voice.resample(samples, 24000, voice.CONVERTER_RATE)
        self.assertLess(abs(len(converted) - voice.CONVERTER_RATE), 64)

    def test_converter_splits_speech_like_openvoice(self):
        import numpy as np

        from backend.voice_service import CHUNK_SECONDS, RATE, chunks

        pieces = chunks(np.zeros(int(21.5 * RATE), dtype=np.float32))
        self.assertEqual([round(len(piece) / RATE, 1) for piece in pieces], [CHUNK_SECONDS, 11.5])
        self.assertEqual(chunks(np.zeros(RATE, dtype=np.float32)), [], "under two seconds of speech is not used")

    def test_unreachable_converter_raises_its_own_error(self):
        import httpx
        import numpy as np

        with patch("httpx.post", side_effect=httpx.ConnectError("synthetic")):
            with self.assertRaises(voice.ConverterUnavailable) as missing:
                voice.embed(np.zeros(100, dtype=np.float32))
        self.assertIn("Computation page", str(missing.exception))

    def test_students_hear_the_base_voice_when_the_converter_fails(self):
        import numpy as np

        custom = {"base": "am_adam", "source": [0.0] * 256, "target": [0.1] * 256, "tau": 0.3}
        with patch.object(voice, "kokoro_samples", return_value=(np.zeros(2400, dtype=np.float32), 24000)) as base, \
                patch.object(voice, "convert", side_effect=voice.ConverterUnavailable("synthetic outage")):
            audio, problem = voice.speak("Synthetic question?", "en", None, custom)
        self.assertTrue(audio.startswith(b"RIFF"))
        self.assertEqual(problem, "synthetic outage")
        self.assertEqual(base.call_args.args[2], "am_adam")
        with patch.object(voice, "kokoro_samples", return_value=(np.zeros(2400, dtype=np.float32), 24000)):
            audio, problem = voice.speak("Synthetic question?", "en", "am_adam", {"base": "am_adam", "unavailable": "no base"})
        self.assertEqual(problem, "no base")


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

    def test_uploaded_pictures_are_processed_during_live_sessions_but_redraws_wait(self):
        from backend import avatar_service
        from backend.db import db

        with db() as conn:
            for table in ("jobs", "exams", "site_settings"):
                conn.execute(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP")
            conn.execute("""INSERT INTO jobs(kind,course_id,actor,priority,payload) VALUES
                            ('avatar',NULL,1,5,'{"mode":"upload","restyle":true}'),
                            ('avatar',NULL,1,0,'{"mode":"upload","restyle":false}')""")
            conn.execute("""INSERT INTO exams(course_id,student_id,mode,language,state) VALUES (1,1,'training','en','asking')""")
            claimed = avatar_service.claim(conn)
            self.assertEqual(claimed["payload"], {"mode": "upload", "restyle": False})
            self.assertFalse(avatar_service.needs_gpu(claimed))
            self.assertIsNone(avatar_service.claim(conn), "the redraw needs the GPU and waits for the session to end")
            conn.execute("UPDATE exams SET state='finished'")
            self.assertTrue(avatar_service.needs_gpu(avatar_service.claim(conn)))
            conn.rollback()

    def test_custom_voices_serve_courses_and_are_deleted_only_when_unused(self):
        from contextlib import contextmanager

        from backend import avatars, voice_studio
        from backend.db import db

        with db() as conn:
            @contextmanager
            def shared():
                yield conn

            admin = {"id": conn.execute("""INSERT INTO accounts(username,role) VALUES ('synthetic-voice-admin','administrator')
                                           RETURNING id""").fetchone()["id"], "role": "administrator",
                     "username": "synthetic-voice-admin"}
            professor = conn.execute("""INSERT INTO accounts(username,role) VALUES ('synthetic-voice-lead','professor')
                                        RETURNING id""").fetchone()["id"]
            course = conn.execute("INSERT INTO courses(title,owner) VALUES ('Synthetic voice course',%s) RETURNING id",
                                  (professor,)).fetchone()["id"]
            archived = conn.execute("""INSERT INTO courses(title,owner,archived_at) VALUES ('Synthetic archived',%s,now())
                                       RETURNING id""", (professor,)).fetchone()["id"]
            vid = conn.execute("""INSERT INTO voices(name,embedding,base_en,base_it,speech_seconds,consent)
                                  VALUES ('Synthetic voice',%s,'am_adam','im_nicola',42,'{"subject":"synthetic"}') RETURNING id""",
                               ([0.01] * 256,)).fetchone()["id"]
            reference = f"custom:{vid}"
            with patch.object(avatars, "db", shared), patch.object(voice_studio, "db", shared), \
                    patch.object(voice, "voice_names", return_value=("af_heart", "if_sara")):
                view = avatars.set_presentation(course, avatars.Presentation(voice_en=reference, voice_it=reference), admin)
                self.assertEqual(view["custom_voice"], {"en": True, "it": True})
                with self.assertRaises(HTTPException) as unknown:
                    avatars.set_presentation(course, avatars.Presentation(voice_en="custom:999999999"), admin)
                self.assertEqual(unknown.exception.status_code, 422)
                conn.execute("UPDATE courses SET voice_it=%s WHERE id=%s", (reference, archived))
                with self.assertRaises(HTTPException) as used:
                    voice_studio.delete_voice(vid, admin)
                self.assertEqual(used.exception.status_code, 409)
                avatars.set_presentation(course, avatars.Presentation(), admin)
                voice_studio.delete_voice(vid, admin)
            self.assertIsNone(conn.execute("SELECT 1 FROM voices WHERE id=%s", (vid,)).fetchone())
            self.assertIsNone(conn.execute("SELECT voice_it FROM courses WHERE id=%s", (archived,)).fetchone()["voice_it"])
            self.assertEqual(voice.resolve(conn, reference, "en"), (None, None), "a deleted voice falls back to the default")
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
