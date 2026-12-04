import logging
import re
import time
import unicodedata
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from pydantic import Field
from psycopg import errors
from psycopg.types.json import Jsonb

from .auth import account, course_access, require
from .db import audit, db, record_metric
from .inference import evaluate
from .privacy import TRANSCRIPT_DAYS
from .questions import Input
from .voice import resolve as resolve_voice, speak, transcribe

router = APIRouter(prefix="/api")
Actor = Annotated[dict, Depends(account)]
INFERENCE_LOCK = 506793
logger = logging.getLogger(__name__)
TERMINAL = {"finished", "stopped", "error"}


def get_exam(conn, actor, eid, lock=False):
    require(actor, "student")
    sql = "SELECT * FROM exams WHERE id=%s AND student_id=%s" + (" FOR UPDATE" if lock else "")
    exam = conn.execute(sql, (eid, actor["id"])).fetchone()
    if not exam:
        raise HTTPException(404, "Session unavailable")
    course_access(conn, actor, exam["course_id"])
    return exam


def question(conn, exam):
    row = conn.execute("""SELECT v.item FROM exam_questions eq JOIN versions v ON eq.version_id=v.id
                          WHERE eq.exam_id=%s AND eq.position=%s""", (exam["id"], exam["position"])).fetchone()
    return row["item"] if row else None


def session_view(conn, exam):
    result = {key: exam[key] for key in ("id", "course_id", "state", "position", "revision", "language", "mode", "input_mode", "consent")}
    item = question(conn, exam)
    result["question"] = (exam["followup"] or item["prompt"]) if item and exam["state"] not in TERMINAL else None
    result["feedback"] = []
    if exam["mode"] == "training" or exam["state"] == "finished":
        result["feedback"] = conn.execute("""SELECT position,attempt,scores,feedback FROM turns WHERE exam_id=%s
                                           ORDER BY position,attempt""", (exam["id"],)).fetchall()
    return result


class Start(Input):
    mode: Literal["training", "simulation"]
    language: Literal["en", "it"]
    length: int = Field(default=3, ge=1, le=12)
    consent: bool = False
    input_mode: Literal["voice", "text"] = "voice"


@router.post("/courses/{cid}/exams")
def start(cid: int, data: Start, actor: Actor):
    require(actor, "student")
    try:
        with db() as conn:
            student = conn.execute(
                "SELECT id FROM accounts WHERE id=%s AND role='student' AND NOT disabled FOR UPDATE",
                (actor["id"],),
            ).fetchone()
            if not student:
                raise HTTPException(403, "Student account unavailable")
            course_access(conn, actor, cid, lock=True)
            eligible = conn.execute("""SELECT p.version_id FROM publications p JOIN versions v ON p.version_id=v.id
                WHERE p.course_id=%s AND p.retired_at IS NULL AND v.item->>'kind'='oral' AND v.item->>'language'=%s
                ORDER BY random() LIMIT %s FOR SHARE OF p""", (cid, data.language, data.length)).fetchall()
            if not eligible:
                raise HTTPException(422, "No published oral questions in this language")
            exam = conn.execute("""INSERT INTO exams(course_id,student_id,mode,language,consent,input_mode)
                                   VALUES (%s,%s,%s,%s,%s,%s) RETURNING *""",
                                (cid, actor["id"], data.mode, data.language, data.consent and TRANSCRIPT_DAYS > 0,
                                 data.input_mode)).fetchone()
            for position, row in enumerate(eligible):
                conn.execute("INSERT INTO exam_questions VALUES (%s,%s,%s)", (exam["id"], position, row["version_id"]))
            audit(conn, actor["id"], cid, "exam.started", exam=exam["id"], mode=data.mode)
            return session_view(conn, exam)
    except errors.UniqueViolation as exc:
        raise HTTPException(409, "An oral session is already active") from exc


@router.get("/exams/policy")
def policy(actor: Actor):
    require(actor, "student")
    return {"transcript_days": TRANSCRIPT_DAYS, "audio_recording": False}


@router.get("/exams/active")
def active(actor: Actor):
    require(actor, "student")
    with db() as conn:
        exam = conn.execute("""SELECT e.* FROM exams e JOIN enrollments n USING (student_id,course_id)
                               JOIN courses c ON c.id=e.course_id AND c.archived_at IS NULL
                               WHERE e.student_id=%s AND state NOT IN ('finished','stopped','error')
                               ORDER BY e.id DESC LIMIT 1""", (actor["id"],)).fetchone()
        return session_view(conn, exam) if exam else None


@router.get("/exams/{eid}")
def read(eid: int, actor: Actor):
    with db() as conn:
        return session_view(conn, get_exam(conn, actor, eid))


def transition(conn, exam, state, *, position=None, followup=None):
    return conn.execute("""UPDATE exams SET state=%s,position=%s,followup=%s,revision=revision+1
                           WHERE id=%s RETURNING *""", (state, exam["position"] if position is None else position,
                                                        followup, exam["id"])).fetchone()


class Control(Input):
    action: Literal["listen", "repeat", "stop", "next", "clarify"]
    revision: int


@router.post("/exams/{eid}/control")
def control(eid: int, data: Control, actor: Actor):
    with db() as conn:
        exam = get_exam(conn, actor, eid, lock=True)
        if exam["state"] in TERMINAL:
            return session_view(conn, exam)
        if data.action != "stop" and data.revision != exam["revision"]:
            raise HTTPException(409, "Session changed. Reload the current turn.")
        if data.action == "stop":
            exam = transition(conn, exam, "stopped")
            audit(conn, actor["id"], exam["course_id"], "exam.stopped", exam=eid)
        elif data.action == "listen" and exam["input_mode"] == "voice" and exam["state"] in {"ready", "asking", "follow-up", "listening"}:
            exam = transition(conn, exam, "listening", followup=exam["followup"])
        elif data.action in {"repeat", "clarify"} and exam["state"] != "next":
            exam = transition(conn, exam, "asking", followup=exam["followup"])
        elif data.action == "next" and exam["state"] == "next":
            exam = advance(conn, exam)
        else:
            raise HTTPException(409, "Action is unavailable in this state")
        return session_view(conn, exam)


def advance(conn, exam):
    row = conn.execute("SELECT 1 FROM exam_questions WHERE exam_id=%s AND position=%s",
                       (exam["id"], exam["position"] + 1)).fetchone()
    if row:
        return transition(conn, exam, "asking", position=exam["position"] + 1)
    audit(conn, exam["student_id"], exam["course_id"], "exam.finished", exam=exam["id"])
    return transition(conn, exam, "finished")


def spoken_text(conn, exam):
    """What the examiner says in the current state: the question or clarification, training feedback before a
    follow-up or the next question, or the simulation summary. Raises 409 when nothing is to be said."""
    eid = exam["id"]
    if exam["state"] == "next" or exam["state"] == "finished":
        if exam["mode"] == "training" and exam["state"] == "next":
            row = conn.execute("""SELECT feedback FROM turns WHERE exam_id=%s AND position=%s
                                  ORDER BY attempt DESC LIMIT 1""", (eid, exam["position"])).fetchone()
            text = row["feedback"] if row else ""
        elif exam["state"] == "finished":
            rows = conn.execute("SELECT feedback FROM turns WHERE exam_id=%s ORDER BY position,attempt", (eid,)).fetchall()
            text = " ".join(row["feedback"] for row in rows)[:2000]
        else:
            raise HTTPException(409, "Speech unavailable")
    else:
        item = question(conn, exam)
        if not item:
            raise HTTPException(409, "No question available")
        text = exam["followup"] or item["prompt"]
        if exam["mode"] == "training" and exam["state"] == "follow-up":
            row = conn.execute("""SELECT feedback FROM turns WHERE exam_id=%s AND position=%s
                                  ORDER BY attempt DESC LIMIT 1""", (eid, exam["position"])).fetchone()
            if row:
                text = row["feedback"][:1000] + " " + text
    if not text.strip():
        raise HTTPException(409, "Speech unavailable")
    return text[:2000]


@router.get("/exams/{eid}/speech/{revision}")
def speech(eid: int, revision: int, actor: Actor):
    with db() as conn:
        exam = get_exam(conn, actor, eid)
        if exam["input_mode"] != "voice" or exam["revision"] != revision or exam["state"] == "stopped":
            raise HTTPException(409, "This turn has changed")
        text = spoken_text(conn, exam)
    started = time.perf_counter()
    try:
        with db() as conn:
            course = conn.execute("SELECT voice_en,voice_it FROM courses WHERE id=%s", (exam["course_id"],)).fetchone()
            voice, custom = resolve_voice(conn, course["voice_it"] if exam["language"] == "it" else course["voice_en"],
                                          exam["language"])
        audio, problem = speak(text, exam["language"], voice, custom)
        if problem:
            logger.warning("Exam %s custom voice unavailable; using its base voice", eid)
            with db() as conn:
                record_metric(conn, "voice_conversion", (time.perf_counter() - started) * 1000, ok=False,
                              course_id=exam["course_id"], language=exam["language"])
    except Exception as exc:
        logger.warning("Exam %s speech synthesis failed (%s)", eid, type(exc).__name__)
        with db() as conn:
            record_metric(conn, "tts", (time.perf_counter() - started) * 1000, ok=False,
                          course_id=exam["course_id"], language=exam["language"])
        raise HTTPException(503, "Local speech synthesis unavailable. Use the written question or typed answers.") from exc
    with db() as conn:
        record_metric(conn, "tts", (time.perf_counter() - started) * 1000, course_id=exam["course_id"],
                      language=exam["language"])
        if get_exam(conn, actor, eid)["revision"] != revision:
            raise HTTPException(409, "This turn has changed")
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


def evaluate_answer(eid, exam, actor, transcript):
    with db() as conn:
        current = get_exam(conn, actor, eid, lock=True)
        if current["revision"] != exam["revision"]:
            return session_view(conn, current)
        item = question(conn, current)
        if not transcript:
            current = transition(conn, current, "listening", followup=current["followup"])
            return dict(session_view(conn, current), notice="Nessuna risposta rilevata." if exam["language"] == "it"
                        else "No speech detected. Try again.")
        if exam["input_mode"] == "voice" and spoken_command(transcript) == "stop":
            return session_view(conn, transition(conn, current, "stopped"))
        if exam["input_mode"] == "voice" and spoken_command(transcript) == "repeat":
            return session_view(conn, transition(conn, current, "asking", followup=current["followup"]))
        count = conn.execute("SELECT count(*) AS n FROM turns WHERE exam_id=%s AND position=%s",
                             (eid, current["position"])).fetchone()["n"]
    with db() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (INFERENCE_LOCK,))
        if get_exam(conn, actor, eid)["revision"] != exam["revision"]:
            return session_view(conn, get_exam(conn, actor, eid))
        started = time.perf_counter()
        try:
            result = evaluate({"transcript": transcript, "language": exam["language"], "allow_followup": count == 0,
                               "spoken_question": exam["followup"] or item["prompt"]}, item)
        except Exception:
            with db() as metrics:
                record_metric(metrics, "evaluation", (time.perf_counter() - started) * 1000, ok=False,
                              course_id=exam["course_id"], language=exam["language"])
            raise
    with db() as conn:
        record_metric(conn, "evaluation", (time.perf_counter() - started) * 1000, course_id=exam["course_id"],
                      language=exam["language"])
    with db() as conn:
        current = get_exam(conn, actor, eid, lock=True)
        if current["revision"] != exam["revision"]:
            return session_view(conn, current)
        if result["clarify"]:
            clarification = item["followups"][0] if item["followups"] else item["prompt"]
            return session_view(conn, transition(conn, current, "asking", followup=clarification))
        keep = current["consent"] and TRANSCRIPT_DAYS > 0
        conn.execute("""INSERT INTO turns(exam_id,position,attempt,scores,feedback,transcript,transcript_expires)
                        VALUES (%s,%s,%s,%s,%s,%s, CASE WHEN %s THEN now()+%s*interval '1 day' ELSE NULL END)""",
                     (eid, current["position"], count, Jsonb(result["scores"]), result["feedback"],
                      transcript if keep else None, keep, TRANSCRIPT_DAYS))
        if count == 0 and result["followup"] and item["followups"]:
            current = transition(conn, current, "follow-up", followup=item["followups"][0])
        else:
            current = advance(conn, current) if current["mode"] == "simulation" else transition(conn, current, "next")
        return session_view(conn, current)


@router.post("/exams/{eid}/answer")
async def answer(eid: int, revision: int, request: Request, actor: Actor):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 3_000_000:
            raise HTTPException(413, "Audio upload is too large")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "Audio upload is empty")
    return await run_in_threadpool(process_answer, eid, actor, revision, "voice", data)


class TextAnswer(Input):
    revision: int
    text: str = Field(min_length=1, max_length=4000)


@router.post("/exams/{eid}/text-answer")
def text_answer(eid: int, data: TextAnswer, actor: Actor):
    text = data.text.strip()
    if not text:
        raise HTTPException(422, "Enter an answer")
    return process_answer(eid, actor, data.revision, "text", text)


SPOKEN_COMMANDS = {
    "stop": {"stop", "ferma", "basta", "interrompi"},
    "repeat": {"repeat", "repeat please", "please repeat", "repeat the question", "can you repeat", "could you repeat",
               "ripeti", "ripeti per favore", "per favore ripeti", "ripeti la domanda", "puoi ripetere",
               "puoi ripetere la domanda", "potresti ripetere",
               # Faster-Whisper writes a lone Italian "ripeti" as "Repetì" without the audio before speech.
               "repeti"},
}


def spoken_command(transcript):
    """The command a whole transcript says, ignoring case, accents and punctuation; None for anything else, so an
    answer that merely contains a command word is still evaluated."""
    text = unicodedata.normalize("NFKD", transcript).encode("ascii", "ignore").decode().lower()
    words = " ".join(re.sub(r"[^a-z']+", " ", text).split())
    return next((name for name, phrases in SPOKEN_COMMANDS.items() if words in phrases), None)


def process_answer(eid, actor, revision, input_mode, data, transcript=None):
    """Evaluate an answer for the turn at `revision`. Voice answers arrive as encoded audio (`data`) or, from the
    streaming examiner, already transcribed (`transcript`)."""
    with db() as conn:
        exam = get_exam(conn, actor, eid, lock=True)
        accepted = {"listening"} if input_mode == "voice" else {"ready", "asking", "follow-up"}
        if exam["input_mode"] != input_mode or exam["state"] not in accepted or exam["revision"] != revision:
            raise HTTPException(409, "This turn is no longer accepting answers")
        exam = transition(conn, exam, "evaluating", followup=exam["followup"])
    try:
        if transcript is not None:
            pass
        elif input_mode == "voice":
            started = time.perf_counter()
            try:
                transcript = transcribe(data, exam["language"])
            except HTTPException:
                raise
            except Exception:
                with db() as conn:
                    record_metric(conn, "transcription", (time.perf_counter() - started) * 1000, ok=False,
                                  course_id=exam["course_id"], language=exam["language"])
                raise
            with db() as conn:
                record_metric(conn, "transcription", (time.perf_counter() - started) * 1000,
                              course_id=exam["course_id"], language=exam["language"])
        else:
            transcript = data
        return evaluate_answer(eid, exam, actor, transcript)
    except Exception as exc:
        with db() as conn:
            current = get_exam(conn, actor, eid, lock=True)
            if current["revision"] == exam["revision"]:
                transition(conn, current, "listening" if input_mode == "voice" else "asking",
                           followup=current["followup"])
        if isinstance(exc, HTTPException):
            raise
        logger.warning("Exam %s evaluation failed (%s)", eid, type(exc).__name__)
        raise HTTPException(503, "Local evaluation unavailable. Reload the current question to try again.") from exc


@router.delete("/exams/{eid}/transcripts")
def delete_transcript(eid: int, actor: Actor):
    with db() as conn:
        exam = get_exam(conn, actor, eid, lock=True)
        conn.execute("UPDATE exams SET consent=false WHERE id=%s", (eid,))
        conn.execute("UPDATE turns SET transcript=NULL,transcript_expires=NULL WHERE exam_id=%s", (eid,))
        audit(conn, actor["id"], exam["course_id"], "exam.transcripts_deleted", exam=eid)
    return {"ok": True}
