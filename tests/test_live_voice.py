"""Streaming examiner: relay credentials, availability messages, answer capture, data-channel commands and access
checks. Inputs are synthetic; no audio device, relay or model is used."""
import asyncio
import base64
import hashlib
import hmac
import os
import unittest
from unittest.mock import patch

import numpy as np
from fastapi import HTTPException

from backend import live_voice, voice


class RelayTests(unittest.TestCase):
    def test_credentials_follow_the_turn_rest_format_and_expire(self):
        with patch.object(live_voice, "TURN_SECRET", "synthetic-secret"):
            username, credential = live_voice.turn_credentials("exam-7", now=1_000_000)
        expiry, subject = username.split(":")
        self.assertEqual(subject, "exam-7")
        self.assertEqual(int(expiry), 1_000_000 + live_voice.CREDENTIAL_SECONDS)
        expected = base64.b64encode(hmac.new(b"synthetic-secret", username.encode(), hashlib.sha1).digest()).decode()
        self.assertEqual(credential, expected)

    def test_browser_uses_only_the_relay_on_the_origin_host(self):
        with patch.dict(os.environ, {"AIUTO_ORIGIN": "https://aiuto.example.edu", "AIUTO_TURN_HOST": ""}), \
                patch.object(live_voice, "TURN_SECRET", "s"), patch.object(live_voice, "TURN_PORT", 13478):
            config = live_voice.ice_config(3)
        self.assertEqual(config["iceTransportPolicy"], "relay")
        server = config["iceServers"][0]
        self.assertEqual(server["urls"], ["turn:aiuto.example.edu:13478?transport=udp",
                                          "turn:aiuto.example.edu:13478?transport=tcp"])
        self.assertTrue(server["username"].endswith(":exam-3"))

    def test_a_tunnel_reaches_the_relay_through_the_tunnel(self):
        origins = "http://193.0.2.10:8270,http://localhost:8270"
        with patch.dict(os.environ, {"AIUTO_ORIGIN": origins, "AIUTO_TURN_HOST": ""}):
            self.assertEqual(live_voice.turn_host("localhost"), "localhost")
            self.assertEqual(live_voice.turn_host("193.0.2.10"), "193.0.2.10")
            self.assertEqual(live_voice.turn_host("attacker.example"), "193.0.2.10")
            self.assertEqual(live_voice.turn_host(None), "193.0.2.10")

    def test_relay_host_can_be_set_and_ipv6_is_bracketed(self):
        with patch.dict(os.environ, {"AIUTO_TURN_HOST": "2001:db8::5"}), patch.object(live_voice, "TURN_SECRET", "s"):
            url = live_voice.ice_config(1)["iceServers"][0]["urls"][0]
        self.assertTrue(url.startswith("turn:[2001:db8::5]:"))

    def test_unavailable_examiner_names_the_fix(self):
        with patch.object(live_voice, "TRANSPORT", "http"):
            self.assertIn("AIUTO_VOICE_TRANSPORT", live_voice.unavailable())
        with patch.object(live_voice, "TRANSPORT", "webrtc"), patch.object(live_voice, "TURN_SECRET", ""):
            self.assertIn("./aiuto bootstrap", live_voice.unavailable())
        with patch.object(live_voice, "TRANSPORT", "webrtc"), patch.object(live_voice, "TURN_SECRET", "s"), \
                patch.object(live_voice.os, "access", return_value=False):
            self.assertIn("./aiuto models", live_voice.unavailable())


class CaptureTests(unittest.TestCase):
    @staticmethod
    def chunk(value, seconds=0.02):
        return (np.full(int(16000 * seconds), value, dtype="<i2")).tobytes()

    def test_preroll_keeps_a_short_window_before_speech(self):
        capture = live_voice.Capture()
        for _ in range(100):  # two seconds of quiet
            capture.add(self.chunk(1))
        self.assertLessEqual(capture.preroll_bytes, (live_voice.PREROLL_SECONDS + 0.02) * 16000 * 2)
        capture.start()
        capture.add(self.chunk(1000))
        samples = capture.samples()
        self.assertAlmostEqual(capture.seconds(), live_voice.PREROLL_SECONDS + 0.02, delta=0.03)
        self.assertAlmostEqual(float(samples[-1]), 1000 / 32768, places=5)

    def test_clear_ends_the_answer(self):
        capture = live_voice.Capture()
        capture.start()
        capture.add(self.chunk(5))
        capture.clear()
        self.assertFalse(capture.active)
        self.assertEqual(capture.seconds(), 0)


class CommandTests(unittest.TestCase):
    def test_only_known_commands_are_accepted_from_the_data_channel(self):
        self.assertEqual(live_voice.command({"type": "sync"}), "sync")
        self.assertEqual(live_voice.command({"type": "submit", "revision": 9}), "submit")
        for message in ({"type": "evaluate"}, {"type": ["sync"]}, "sync", None, ["sync"], {"command": "stop"}):
            self.assertIsNone(live_voice.command(message))


class SpokenCommandTests(unittest.TestCase):
    def test_spoken_commands_ignore_case_accents_and_punctuation(self):
        from backend.exams import spoken_command

        # Regression: Faster-Whisper heard the synthetic Italian "Ripeti." as "Repetì." and it was graded as an answer.
        for text in ("Repetì.", "ripeti", " Ripeti! ", "Puoi ripetere la domanda?", "Repeat.", "Repeat the question."):
            self.assertEqual(spoken_command(text), "repeat", text)
        for text in ("Stop.", "FERMA!", "basta"):
            self.assertEqual(spoken_command(text), "stop", text)
        for text in ("", "Registers repeat the value", "Non ripeti mai lo stesso indirizzo.", "Stop bits frame each byte."):
            self.assertIsNone(spoken_command(text), text)


class SpeechTests(unittest.TestCase):
    def test_sentences_start_short_and_merge_fragments(self):
        text = "Explain registers. Why? Use an example from the course, and compare it with memory. Ok."
        pieces = voice.sentences(text)
        self.assertEqual(pieces[0], "Explain registers.")
        self.assertEqual(" ".join(pieces), text)
        self.assertTrue(all(len(piece) >= 2 for piece in pieces))
        self.assertEqual(voice.sentences("  "), [])

    def test_a_long_first_sentence_starts_with_its_first_clause(self):
        text = "Your answer explains loads correctly, but it does not say how a store chooses its address. Try again."
        pieces = voice.sentences(text)
        self.assertEqual(pieces[0], "Your answer explains loads correctly,")
        self.assertEqual(" ".join(pieces), text)
        self.assertEqual(voice.sentences("Short, and then a long clause without any further commas at all here."),
                         ["Short, and then a long clause without any further commas at all here."])

    def test_custom_voice_failure_speaks_the_base_voice(self):
        calls = []

        def kokoro(text, language, name):
            calls.append(name)
            return np.zeros(2400, dtype=np.float32), 24000

        custom = {"base": "bf_emma", "unavailable": "converter down"}
        with patch.object(voice, "kokoro_samples", side_effect=kokoro):
            samples, problem = voice.speech_samples("Hello.", "en", None, custom, 24000)
        self.assertEqual(calls, ["bf_emma"])
        self.assertEqual(problem, "converter down")
        self.assertEqual(len(samples), 2400)

    def test_kokoro_uses_the_gpu_when_present_and_keeps_the_cpu_fallback(self):
        both = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        providers = voice.kokoro_providers(both, "cuda")
        self.assertEqual(providers[0][0], "CUDAExecutionProvider")
        self.assertEqual(providers[0][1]["cudnn_conv_algo_search"], "HEURISTIC")
        # Regression: an unbounded CUDA pool left Faster-Whisper out of GPU memory during a long session.
        self.assertEqual(providers[0][1]["arena_extend_strategy"], "kSameAsRequested")
        self.assertEqual(int(providers[0][1]["gpu_mem_limit"]), voice.KOKORO_GPU_BYTES)
        self.assertEqual(providers[-1], "CPUExecutionProvider")
        self.assertEqual(voice.kokoro_providers(["CPUExecutionProvider"], "cuda"), ["CPUExecutionProvider"])
        self.assertEqual(voice.kokoro_providers(both, "cpu"), ["CPUExecutionProvider"])

    def test_a_failed_gpu_synthesis_is_spoken_on_the_cpu(self):
        # Regression: the CUDA pool ran out during a long session and the reply was lost.
        class Engine:
            def __init__(self, provider, result):
                self.provider, self.result = provider, result
                self.sess = self

            def get_providers(self):
                return [self.provider]

            def create(self, text, **_):
                if isinstance(self.result, Exception):
                    raise self.result
                return self.result

        gpu = Engine("CUDAExecutionProvider", RuntimeError("BFCArena: failed to allocate"))
        cpu = Engine("CPUExecutionProvider", (np.zeros(10, dtype=np.float32), 24000))
        with patch.object(voice, "kokoro", return_value=gpu), patch.object(voice, "kokoro_cpu", return_value=cpu), \
                self.assertLogs("backend.voice", "WARNING"):
            samples, rate = voice.kokoro_samples("Hello.", "en")
        self.assertEqual((len(samples), rate), (10, 24000))
        with patch.object(voice, "kokoro", return_value=cpu), patch.object(cpu, "create", side_effect=OSError("x")):
            with self.assertRaises(OSError):
                voice.kokoro_samples("Hello.", "en")

    def test_pcm_conversion_round_trips_and_clips(self):
        data = live_voice.pcm16(np.array([0.5, -2.0, 2.0], dtype=np.float32))
        values = live_voice.float32(data)
        self.assertAlmostEqual(float(values[0]), 0.5, places=3)
        self.assertEqual((float(values[1]) <= -0.999, float(values[2]) >= 0.999), (True, True))


class TeardownTests(unittest.TestCase):
    def test_closing_from_a_pipeline_task_still_closes_the_connection(self):
        events = []

        async def scenario():
            session = live_voice.LiveSession(41, {"id": 1, "role": "student"}, "token", 1, "en")
            live_voice.LIVE[41] = session
            caller = None

            class Connection:
                async def disconnect(self):
                    events.append("disconnect")

            class Worker:
                async def cancel(self):
                    events.append("cancel")
                    caller.cancel()  # Cancelling the pipeline cancels the pipeline task that asked to close.

            session.connection, session.worker = Connection(), Worker()

            async def pipeline_task():
                await session.close()
                await asyncio.sleep(1)

            caller = asyncio.get_running_loop().create_task(pipeline_task())
            await asyncio.sleep(0.05)
            await session.close()  # A second close does nothing.
            return 41 in live_voice.LIVE

        self.assertFalse(asyncio.run(scenario()))
        self.assertEqual(events, ["disconnect", "cancel"])


class AccessTests(unittest.TestCase):
    def test_only_students_can_open_a_live_examiner(self):
        for role in ("professor", "administrator", "auditor"):
            with self.assertRaises(HTTPException) as caught:
                live_voice.live_exam({"id": 1, "role": role}, 1)
            self.assertEqual(caught.exception.status_code, 403)

    @unittest.skipUnless(os.getenv("AIUTO_DB_PASSWORD"), "Database tests use the Compose database")
    def test_a_student_cannot_open_another_students_session(self):
        with self.assertRaises(HTTPException) as caught:
            live_voice.live_exam({"id": -1, "role": "student"}, 2**62)
        self.assertEqual(caught.exception.status_code, 404)

    def test_live_routes_require_a_signed_in_account(self):
        from backend.api import app
        from backend.auth import account

        routes = {(route.path, method): route for route in app.routes for method in getattr(route, "methods", ())}
        for method in ("GET", "POST", "DELETE"):
            route = routes[("/api/exams/{eid}/live", method)]
            self.assertIn(account, [dependency.call for dependency in route.dependant.dependencies])


if __name__ == "__main__":
    unittest.main()
