"""Streaming spoken examiner: Pipecat SmallWebRTCTransport, Silero VAD and sentence-by-sentence speech.

The browser sends microphone audio and receives the examiner's voice over one WebRTC connection. Both directions pass
through the TURN relay (`turn` service), because the web container is only reachable on its private networks. The exam
state machine, revision checks, transcription and evaluation are those of backend.exams and backend.voice: this module
only decides when a turn starts and ends, and streams speech as each sentence is ready.

One pipeline runs per live exam in this process (uvicorn runs a single worker). Messages from the browser's data
channel are untrusted and limited to a few commands; every database step re-checks the student's sign-in, course
access and the exam revision.
"""
import asyncio
import base64
import hashlib
import hmac
import logging
import os
import sys
import time
from collections import deque
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from . import voice
from .auth import allowed_origins, primary_origin, token_hash
from .db import db, record_metric
from .exams import Actor, TERMINAL, get_exam, process_answer, session_view, spoken_text, transition
from .questions import Input

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)

TRANSPORT = os.getenv("AIUTO_VOICE_TRANSPORT", "webrtc").strip().lower()
TURN_SECRET = os.getenv("AIUTO_TURN_PASSWORD", "")
TURN_PORT = int(os.getenv("AIUTO_TURN_PORT", "3478"))
STOP_SECONDS = float(os.getenv("AIUTO_VAD_STOP_SECS", "0.7"))
LIVE_LIMIT = int(os.getenv("AIUTO_LIVE_SESSIONS", "4"))
BARGE_IN = os.getenv("AIUTO_VOICE_BARGE_IN", "true").strip().lower() not in {"0", "false", "no"}
CREDENTIAL_SECONDS = 4 * 3600
IN_RATE, OUT_RATE = 16000, 24000
PREROLL_SECONDS = 0.4
SILENCE_SECONDS = 10
WATCH_SECONDS = 2
MODEL_FILES = ("whisper/model.bin", "kokoro/kokoro-v1.0.onnx", "kokoro/voices-v1.0.bin")
LIVE = {}  # exam id -> LiveSession


def turn_host(page_host=None):
    """The relay's host name for the browser: AIUTO_TURN_HOST, else the host the page was opened with when it is one
    of the configured origins (so a tunnel to localhost also reaches the relay through the tunnel), else the host of
    the primary origin."""
    configured = os.getenv("AIUTO_TURN_HOST", "").strip()
    if configured:
        return configured
    hosts = [urlsplit(origin).hostname for origin in allowed_origins()]
    if page_host and page_host in hosts:
        return page_host
    return urlsplit(primary_origin()).hostname or "localhost"


def turn_credentials(subject, now=None):
    """Short-lived TURN credentials in coturn's REST format: the username carries the expiry time, the password is
    an HMAC of it with the shared secret. Nothing is stored."""
    username = f"{int((now or time.time()) + CREDENTIAL_SECONDS)}:{subject}"
    digest = hmac.new(TURN_SECRET.encode(), username.encode(), hashlib.sha1).digest()
    return username, base64.b64encode(digest).decode()


def ice_config(eid, page_host=None):
    """Browser RTCPeerConnection settings: relay only, through this deployment's TURN service."""
    host = turn_host(page_host)
    if ":" in host:
        host = f"[{host}]"
    username, credential = turn_credentials(f"exam-{eid}")
    urls = [f"turn:{host}:{TURN_PORT}?transport=udp", f"turn:{host}:{TURN_PORT}?transport=tcp"]
    return {"iceServers": [{"urls": urls, "username": username, "credential": credential}],
            "iceTransportPolicy": "relay"}


def unavailable():
    """Why the streaming examiner cannot run here, as an actionable message, or None when it can."""
    if TRANSPORT != "webrtc":
        return "The streaming examiner is turned off (AIUTO_VOICE_TRANSPORT). Spoken practice uses recorded answers."
    if not TURN_SECRET:
        return "The media relay is not configured. Run ./aiuto bootstrap to add AIUTO_TURN_PASSWORD, then ./aiuto start."
    try:
        quiet_pipecat()
        import aiortc  # noqa: F401
        import pipecat.transports.smallwebrtc.transport  # noqa: F401
    except ImportError:
        return "The streaming examiner is not installed in this image. Rebuild with ./aiuto bootstrap."
    for name in MODEL_FILES:
        if not os.access(os.path.join("/models", name), os.R_OK):
            return "Local speech models are missing. Run ./aiuto models and ./aiuto start, or use typed practice."
    return None


def pcm16(samples):
    import numpy as np

    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def float32(data):
    import numpy as np

    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


class Capture:
    """Microphone audio of one answer: a short pre-roll before speech is detected, then everything until the answer
    is committed, so a pause shorter than the transcription time does not split the answer."""

    def __init__(self, rate=IN_RATE):
        self.rate = rate
        self.preroll = deque()
        self.preroll_bytes = 0
        self.chunks = []
        self.size = 0
        self.active = False

    def add(self, data):
        if self.active:
            self.chunks.append(data)
            self.size += len(data)
            return
        self.preroll.append(data)
        self.preroll_bytes += len(data)
        while self.preroll and self.preroll_bytes - len(self.preroll[0]) >= PREROLL_SECONDS * self.rate * 2:
            self.preroll_bytes -= len(self.preroll.popleft())

    def start(self):
        if not self.active:
            self.active = True
            self.chunks, self.size = list(self.preroll), self.preroll_bytes
            self.preroll.clear()
            self.preroll_bytes = 0

    def seconds(self):
        return self.size / (2 * self.rate)

    def samples(self):
        return float32(b"".join(self.chunks))

    def clear(self):
        self.active = False
        self.chunks, self.size = [], 0


COMMANDS = {"sync", "interrupt", "submit", "pause"}


def command(message):
    """The command in a data-channel message, or None for anything else."""
    kind = message.get("type") if isinstance(message, dict) else None
    return kind if isinstance(kind, str) and kind in COMMANDS else None


def session_valid(conn, token, actor_id):
    return conn.execute("""SELECT 1 FROM login_sessions s JOIN accounts a ON a.id=s.actor
                           WHERE s.token_hash=%s AND s.actor=%s AND s.expires_at>now() AND NOT a.disabled""",
                        (token, actor_id)).fetchone() is not None


def checked(conn, session, lock=False):
    """The exam, after re-checking the sign-in, the role, ownership and course access."""
    if not session_valid(conn, session.token, session.actor["id"]):
        raise HTTPException(401, "Session expired")
    return get_exam(conn, session.actor, session.eid, lock=lock)


def read_view(session):
    with db() as conn:
        return session_view(conn, checked(conn, session))


def listen_view(session, revision):
    """Start listening for the answer to the turn at `revision`, as the control endpoint's listen action does."""
    with db() as conn:
        exam = checked(conn, session, lock=True)
        if exam["revision"] == revision and exam["input_mode"] == "voice" and \
                exam["state"] in {"ready", "asking", "follow-up", "listening"}:
            exam = transition(conn, exam, "listening", followup=exam["followup"])
        return session_view(conn, exam)


def speech_plan(session, revision):
    """The text to speak for the turn at `revision` and the voice to speak it in, or None if the turn changed."""
    with db() as conn:
        exam = checked(conn, session)
        if exam["revision"] != revision or exam["state"] in {"stopped", "error"}:
            return None
        try:
            text = spoken_text(conn, exam)
        except HTTPException:
            return None
        course = conn.execute("SELECT voice_en,voice_it FROM courses WHERE id=%s", (exam["course_id"],)).fetchone()
        name = course["voice_it"] if exam["language"] == "it" else course["voice_en"]
        spoken, custom = voice.resolve(conn, name, exam["language"])
        return text, spoken, custom


def metric(session, kind, ms, ok=True):
    try:
        with db() as conn:
            record_metric(conn, kind, ms, ok=ok, course_id=session.course_id, language=session.language)
    except Exception:  # Metrics never interrupt a turn.
        logger.warning("Could not record the %s metric", kind)


class LiveSession:
    def __init__(self, eid, actor, token, course_id, language):
        self.eid, self.actor, self.token = eid, actor, token
        self.course_id, self.language = course_id, language
        self.connection = None
        self.worker = None
        self.task = None
        self.closed = False

    async def close(self):
        if self.closed:
            return
        self.closed = True
        if LIVE.get(self.eid) is self:
            del LIVE[self.eid]
        # Tear down in a task of its own: when a pipeline task calls close(), cancelling the pipeline would
        # otherwise cancel the caller before the connection is closed.
        TEARDOWNS.add(task := asyncio.get_running_loop().create_task(self.teardown()))
        task.add_done_callback(TEARDOWNS.discard)
        await asyncio.sleep(0)

    async def teardown(self):
        try:
            if self.connection is not None:
                await self.connection.disconnect()
            if self.worker is not None:
                await self.worker.cancel()
        except Exception:
            logger.warning("Live session %s did not close cleanly", self.eid, exc_info=True)


TEARDOWNS = set()


QUIETED = []


def quiet_pipecat():
    """Pipecat logs through loguru at debug level by default, frames with their content included; keep warnings
    only. Runs once, before Pipecat is first imported."""
    if QUIETED:
        return
    from loguru import logger as loguru

    loguru.remove()
    loguru.add(sys.stderr, level="WARNING")
    QUIETED.append(True)


def conductor_class():
    from pipecat.frames.frames import (
        BotStoppedSpeakingFrame, InputAudioRawFrame, InputTransportMessageFrame,
        InterruptionFrame, OutputAudioRawFrame, OutputTransportMessageUrgentFrame, StartFrame,
        VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
    )
    from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

    class Conductor(FrameProcessor):
        """Runs the oral exam turn by turn: speaks, listens, transcribes and evaluates. Every asynchronous step
        carries the `generation` it started in; an interruption, a sync or a new turn increments it, so late
        results are dropped and queued speech is cleared."""

        def __init__(self, session):
            super().__init__(name=f"exam-{session.eid}")
            self.session = session
            self.generation = 0
            self.phase = "idle"  # speaking | listening | transcribing | evaluating | idle
            self.state = None
            self.revision = None
            self.capture = Capture()
            self.listen_since = 0.0
            self.heard = False
            self.ended_at = None
            self.answered_at = None
            self.lock = asyncio.Lock()
            self.speaker = None
            self.pending = None
            self.awaiting = None  # (generation, continuation) once all speech of a turn is queued
            self.play_until = 0.0
            self.finisher = None

        # Frames

        async def process_frame(self, frame, direction):
            await super().process_frame(frame, direction)
            if isinstance(frame, InputAudioRawFrame):
                self.on_audio(frame.audio)
                return
            if isinstance(frame, VADUserStartedSpeakingFrame):
                self.on_speech_started()
                return
            if isinstance(frame, VADUserStoppedSpeakingFrame):
                self.on_speech_stopped()
                return
            if isinstance(frame, InputTransportMessageFrame):
                name = command(frame.message)
                if name:
                    self.create_task(self.run_command(name))
                return
            if isinstance(frame, BotStoppedSpeakingFrame) and direction == FrameDirection.UPSTREAM:
                self.on_bot_stopped()
            await self.push_frame(frame, direction)
            if isinstance(frame, StartFrame):
                self.create_task(self.watch())

        # Messages to the browser

        async def send(self, message):
            await self.push_frame(OutputTransportMessageUrgentFrame(message=message))

        async def activity(self, name):
            self.phase = name
            await self.send({"type": "activity", "activity": name})

        # Turn handling

        async def run_command(self, name):
            if name == "submit":
                if self.phase == "listening" and self.capture.active:
                    self.on_speech_stopped(forced=True)
                elif self.phase == "listening":
                    await self.notice()
                return
            async with self.lock:
                await self.interrupt()
                if name == "pause":
                    await self.activity("idle")
                elif name == "interrupt":
                    await self.apply(await asyncio.to_thread(listen_view, self.session, self.revision))
                else:
                    await self.apply(await asyncio.to_thread(read_view, self.session))

        async def interrupt(self):
            """Stop speaking and drop pending work of the current generation."""
            self.generation += 1
            self.awaiting = None
            for task in (self.speaker, self.finisher):
                if task is not None and not task.done():
                    task.cancel()
            if self.pending is not None and not self.pending.done() and self.phase == "transcribing":
                self.pending.cancel()
            self.capture.clear()
            await self.push_frame(InterruptionFrame())

        async def apply(self, view):
            """Act on the exam state returned by the database, as the browser's renderTurn does."""
            self.state, self.revision = view["state"], view["revision"]
            await self.send({"type": "exam", "exam": view})
            state = view["state"]
            if state in {"stopped", "error"}:
                await self.activity("idle")
                self.create_task(self.session.close())
            elif state == "listening":
                await self.start_listening()
            elif state == "evaluating":
                await self.activity("evaluating")
            elif state == "finished":
                if view["mode"] == "simulation" and view["feedback"]:
                    await self.speak(None)
                else:
                    await self.activity("idle")
            elif state == "next":
                await self.speak(None)
            else:
                await self.speak("listen")

        async def start_listening(self):
            self.capture.clear()
            self.heard = False
            self.listen_since = time.monotonic()
            await self.activity("listening")

        async def notice(self):
            text = "Nessuna risposta rilevata." if self.session.language == "it" else "No speech detected. Try again."
            await self.send({"type": "notice", "notice": text})

        # Speech output

        async def speak(self, then):
            generation = self.generation
            await self.activity("speaking")
            self.speaker = self.create_task(self.speak_turn(generation, self.revision, then))

        async def speak_turn(self, generation, revision, then):
            session = self.session
            started = time.monotonic()
            try:
                plan = await asyncio.to_thread(speech_plan, session, revision)
                if plan is None:
                    if generation == self.generation:
                        async with self.lock:
                            await self.apply(await asyncio.to_thread(read_view, session))
                    return
                text, spoken, custom = plan
                first = True
                conversion_failed = False
                for sentence in voice.sentences(text):
                    samples, problem = await asyncio.to_thread(voice.speech_samples, sentence, session.language,
                                                               spoken, custom, OUT_RATE)
                    if generation != self.generation:
                        return
                    conversion_failed = conversion_failed or problem is not None
                    now = time.monotonic()
                    await self.push_frame(OutputAudioRawFrame(audio=pcm16(samples), sample_rate=OUT_RATE,
                                                              num_channels=1))
                    self.play_until = max(self.play_until, now) + len(samples) / OUT_RATE
                    if first:
                        first = False
                        await asyncio.to_thread(metric, session, "tts", (now - started) * 1000)
                        if self.answered_at is not None:
                            # From the estimated end of the student's speech to the first examiner audio sent.
                            elapsed = (now - self.answered_at) * 1000
                            self.answered_at = None
                            await asyncio.to_thread(metric, session, "voice_response", elapsed)
                            await self.send({"type": "timing", "response_ms": round(elapsed)})
                if conversion_failed:
                    logger.warning("Exam %s custom voice unavailable; using its base voice", session.eid)
                    await asyncio.to_thread(metric, session, "voice_conversion", 0, False)
                self.awaiting = (generation, then)
                self.finisher = self.create_task(self.finish_speaking(generation))
            except asyncio.CancelledError:
                raise
            except HTTPException as exc:
                if exc.status_code == 401:
                    await session.close()
                    return
                raise
            except Exception as exc:
                logger.warning("Exam %s speech synthesis failed (%s)", session.eid, type(exc).__name__)
                await asyncio.to_thread(metric, session, "tts", (time.monotonic() - started) * 1000, False)
                if generation == self.generation:
                    await self.send({"type": "error", "detail": "Local speech synthesis unavailable. "
                                     "Use the written question or typed answers."})
                    await self.activity("idle")

        def on_bot_stopped(self):
            # The output goes quiet between sentences when synthesis is slower than playback; only the end of the
            # last queued sentence ends the turn.
            if self.awaiting and time.monotonic() >= self.play_until - 0.3:
                self.create_task(self.speech_finished(self.awaiting[0]))

        async def finish_speaking(self, generation):
            # Fallback when the transport reports no stop, for example after a reconnect.
            await asyncio.sleep(max(0.0, self.play_until - time.monotonic()) + 1.0)
            await self.speech_finished(generation)

        async def speech_finished(self, generation):
            if not self.awaiting or self.awaiting[0] != generation or generation != self.generation:
                return
            then = self.awaiting[1]
            self.awaiting = None
            if self.finisher is not None and self.finisher is not asyncio.current_task():
                self.finisher.cancel()
            async with self.lock:
                if generation != self.generation:
                    return
                if then == "listen":
                    await self.apply(await asyncio.to_thread(listen_view, self.session, self.revision))
                else:
                    await self.activity("idle")

        # Speech input

        def on_audio(self, data):
            self.capture.add(data)
            if self.phase == "listening":
                if self.capture.seconds() > voice.ANSWER_LIMIT_SECONDS:
                    self.on_speech_stopped(forced=True)
                elif not self.heard and time.monotonic() - self.listen_since > SILENCE_SECONDS:
                    self.listen_since = time.monotonic()
                    self.create_task(self.notice())

        def on_speech_started(self):
            if self.phase == "listening":
                self.heard = True
                self.capture.start()
            elif self.phase == "transcribing":
                # The student went on speaking: keep the answer open and drop the transcription under way.
                if self.pending is not None:
                    self.pending.cancel()
                self.phase = "listening"
                self.heard = True
            elif self.phase == "speaking" and BARGE_IN and self.state in {"ready", "asking", "follow-up", "listening"}:
                self.capture.start()
                self.create_task(self.barge_in())

        async def barge_in(self):
            async with self.lock:
                kept = list(self.capture.chunks)
                await self.interrupt()
                view = await asyncio.to_thread(listen_view, self.session, self.revision)
                await self.apply(view)
                if view["state"] == "listening":
                    self.heard = True
                    self.capture.start()
                    self.capture.chunks, self.capture.size = kept + self.capture.chunks, \
                        sum(map(len, kept)) + self.capture.size

        def on_speech_stopped(self, forced=False):
            if self.phase != "listening" or not self.capture.active:
                return
            self.ended_at = time.monotonic() - (0 if forced else STOP_SECONDS)
            self.phase = "transcribing"
            self.pending = self.create_task(self.finish_answer(self.generation, self.revision))

        async def finish_answer(self, generation, revision):
            session = self.session
            started = time.monotonic()
            samples = self.capture.samples()
            try:
                transcript = await asyncio.to_thread(voice.transcribe_samples, samples, session.language)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Exam %s transcription failed (%s)", session.eid, type(exc).__name__)
                await asyncio.to_thread(metric, session, "transcription", (time.monotonic() - started) * 1000, False)
                if generation == self.generation:
                    self.capture.clear()
                    await self.send({"type": "error", "detail": "Local speech recognition unavailable. "
                                     "Reload the question or use typed practice."})
                    await self.start_listening()
                return
            if generation != self.generation or self.phase != "transcribing":
                return
            await asyncio.to_thread(metric, session, "transcription", (time.monotonic() - started) * 1000)
            self.capture.clear()
            if not transcript:
                await self.notice()
                await self.start_listening()
                return
            async with self.lock:
                if generation != self.generation:
                    return
                await self.activity("evaluating")
                self.answered_at = self.ended_at
                try:
                    view = await asyncio.to_thread(process_answer, session.eid, session.actor, revision, "voice",
                                                   None, transcript)
                except HTTPException as exc:
                    if exc.status_code == 401:
                        await session.close()
                        return
                    if exc.status_code == 503:
                        await self.send({"type": "error", "detail": exc.detail})
                    view = await asyncio.to_thread(read_view, session)
                    self.answered_at = None
                if generation == self.generation:
                    self.generation += 1
                    await self.apply(view)

        # Supervision

        async def watch(self):
            """Close the call when the sign-in, course access or session ends, and follow changes made elsewhere
            (another tab, the HTTP controls). The browser sends the first sync once its data channel is open."""
            while not self.session.closed:
                await asyncio.sleep(WATCH_SECONDS)
                if self.lock.locked() or self.phase in {"transcribing", "evaluating"}:
                    continue
                try:
                    view = await asyncio.to_thread(read_view, self.session)
                except HTTPException:
                    await self.session.close()
                    return
                except Exception:
                    continue
                if view["revision"] != self.revision and not self.lock.locked() and self.phase != "transcribing":
                    await self.run_command("sync")
                elif view["state"] in TERMINAL and self.phase == "idle":
                    await asyncio.sleep(5)
                    await self.session.close()
                    return

    return Conductor


async def open_session(session, sdp, kind):
    """Answer the browser's offer and start the exam pipeline on the connection."""
    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADParams
    from pipecat.pipeline.pipeline import Pipeline
    from pipecat.pipeline.worker import PipelineParams, PipelineWorker
    from pipecat.processors.audio.vad_processor import VADProcessor
    from pipecat.transports.base_transport import TransportParams
    from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
    from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
    from pipecat.workers.runner import WorkerRunner

    connection = SmallWebRTCConnection(ice_servers=[])
    session.connection = connection
    await connection.initialize(sdp=sdp, type=kind)
    transport = SmallWebRTCTransport(webrtc_connection=connection, params=TransportParams(
        audio_in_enabled=True, audio_out_enabled=True, audio_in_sample_rate=IN_RATE, audio_out_sample_rate=OUT_RATE,
        audio_in_passthrough=True))
    # A browser that stops sending audio during silence ends the answer after the same delay as silence does.
    vad = VADProcessor(vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=STOP_SECONDS)),
                       audio_idle_timeout=STOP_SECONDS)
    conductor = conductor_class()(session)
    worker = PipelineWorker(Pipeline([transport.input(), vad, conductor, transport.output()]),
                            params=PipelineParams(audio_in_sample_rate=IN_RATE, audio_out_sample_rate=OUT_RATE),
                            enable_rtvi=False, enable_turn_tracking=False, idle_timeout_secs=None,
                            check_dangling_tasks=False)
    session.worker = worker

    @transport.event_handler("on_client_disconnected")
    async def disconnected(_transport, _client):
        await session.close()

    runner = WorkerRunner(handle_sigint=False, check_dangling_tasks=False)
    await runner.add_workers(worker)
    session.task = asyncio.create_task(runner.run())
    return connection.get_answer()


def warm_models():
    try:
        voice.whisper()
        voice.kokoro()
    except Exception as exc:  # The turn that needs the model reports the problem.
        logger.warning("Speech models could not be loaded in advance (%s)", type(exc).__name__)


class Offer(Input):
    sdp: str = Field(min_length=1, max_length=20000)
    type: Literal["offer"]


def live_exam(actor, eid):
    with db() as conn:
        exam = get_exam(conn, actor, eid)
        if exam["input_mode"] != "voice" or exam["state"] in TERMINAL:
            raise HTTPException(409, "This session has no spoken turns")
        return exam


@router.get("/exams/{eid}/live")
def live_settings(eid: int, request: Request, actor: Actor):
    live_exam(actor, eid)
    problem = unavailable()
    if problem:
        raise HTTPException(503, problem)
    return {"ice": ice_config(eid, request.url.hostname), "stop_seconds": STOP_SECONDS, "barge_in": BARGE_IN}


@router.post("/exams/{eid}/live")
async def live_connect(eid: int, offer: Offer, request: Request, actor: Actor):
    exam = await asyncio.to_thread(live_exam, actor, eid)
    problem = unavailable()
    if problem:
        raise HTTPException(503, problem)
    previous = LIVE.get(eid)
    if previous is not None:
        await previous.close()  # A reconnect replaces the earlier call and its queued speech.
    if len(LIVE) >= LIVE_LIMIT:
        raise HTTPException(503, "Too many spoken sessions are running. Try again shortly or use typed practice.")
    quiet_pipecat()
    session = LiveSession(eid, {"id": actor["id"], "role": actor["role"], "username": actor["username"]},
                          token_hash(request.cookies.get("aiuto_session", "")), exam["course_id"], exam["language"])
    LIVE[eid] = session
    # Load the speech models while the call is set up, so the first answer does not wait for them.
    asyncio.get_running_loop().run_in_executor(None, warm_models)
    try:
        return await open_session(session, offer.sdp, offer.type)
    except Exception as exc:
        await session.close()
        logger.warning("Exam %s live connection failed (%s)", eid, type(exc).__name__)
        raise HTTPException(503, "The streaming examiner could not start. Reload to use recorded answers.") from exc


@router.delete("/exams/{eid}/live")
async def live_disconnect(eid: int, actor: Actor):
    with db() as conn:
        get_exam(conn, actor, eid)
    session = LIVE.get(eid)
    if session is not None and session.actor["id"] == actor["id"]:
        await session.close()
    return {"ok": True}
