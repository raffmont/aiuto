"""Administrator console: dashboard, settings, course records, Moodle overview, computation and analytics."""
import gc
import os
import subprocess
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import Field

from .auth import account, require
from .db import audit, db
from .questions import Input
from .settings_store import effective, save, save_secret, validate
from .sso import enabled_providers

router = APIRouter(prefix="/api/admin")
Actor = Annotated[dict, Depends(account)]
LIVE = "state NOT IN ('finished','stopped','error')"
MODEL_ASSETS = {
    "Language model (Qwen3 8B)": "Qwen3-8B-Q4_K_M.gguf",
    "Speech recognition (Whisper)": "whisper/model.bin",
    "Speech synthesis (Kokoro)": "kokoro/kokoro-v1.0.onnx",
    "Kokoro voices": "kokoro/voices-v1.0.bin",
    "Avatar image model (SDXL base 1.0)": "sdxl/unet/diffusion_pytorch_model.fp16.safetensors",
    "Avatar face detector (YuNet)": "yunet/face_detection_yunet_2023mar.onnx",
    "Voice converter (OpenVoice V2)": "openvoice/checkpoint.pth",
}
LOGO_TYPES = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}


def admin(actor):
    require(actor, "administrator")


def gpu_status():
    """Query the GPU through nvidia-smi, which the NVIDIA runtime provides in the web container."""
    fields = "name,memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw,driver_version"
    try:
        output = subprocess.run(["nvidia-smi", f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=5, check=True).stdout
        apps = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory",
                               "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return {"available": False, "devices": [], "processes": []}

    def number(value):
        try:
            return float(value)
        except ValueError:
            return None

    devices = []
    for line in output.strip().splitlines():
        name, used, total, utilization, temperature, power, driver = [part.strip() for part in line.split(",")]
        devices.append({"name": name, "memory_used_mib": number(used), "memory_total_mib": number(total),
                        "utilization_percent": number(utilization), "temperature_c": number(temperature),
                        "power_w": number(power), "driver": driver})
    processes = []
    for line in apps.strip().splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) == 3:
            processes.append({"pid": parts[0], "name": Path(parts[1]).name, "memory_mib": number(parts[2])})
    return {"available": True, "devices": devices, "processes": processes}


def llm_status():
    try:
        response = httpx.get("http://llm:8080/health", timeout=2, trust_env=False)
        return {"healthy": response.status_code == 200, "detail": response.json().get("status", "")}
    except (httpx.HTTPError, ValueError):
        return {"healthy": False, "detail": "unreachable"}


def converter_status():
    from .voice import CONVERTER_URL

    try:
        response = httpx.get(CONVERTER_URL + "/health", timeout=2, trust_env=False)
        details = response.json()
        return {"healthy": response.status_code == 200, "installed": bool(details.get("installed")),
                "loaded": bool(details.get("loaded")), "device": details.get("device")}
    except (httpx.HTTPError, ValueError):
        return {"healthy": False, "installed": None, "loaded": False, "device": None}


def services(conn):
    rows = conn.execute("""SELECT name,details,updated_at,updated_at>now()-interval '1 minute' AS alive
                           FROM service_status ORDER BY name""").fetchall()
    from . import voice

    return {"llm": llm_status(), "heartbeats": rows, "speech_loaded": voice.loaded(), "converter": converter_status()}


def queue_counts(conn):
    return conn.execute("""SELECT
        count(*) FILTER (WHERE state='queued') AS queued,
        count(*) FILTER (WHERE state='running') AS running,
        count(*) FILTER (WHERE state='failed' AND updated_at>now()-interval '1 day') AS failed_day,
        count(*) FILTER (WHERE state='done' AND updated_at>now()-interval '1 day') AS done_day
        FROM jobs""").fetchone()


def latency(conn, days):
    return conn.execute("""SELECT kind, count(*) AS samples, count(*) FILTER (WHERE NOT ok) AS failures,
        round(percentile_cont(0.5) WITHIN GROUP (ORDER BY ms))::int AS p50,
        round(percentile_cont(0.95) WITHIN GROUP (ORDER BY ms))::int AS p95, max(ms) AS max
        FROM metrics WHERE at>now()-%s*interval '1 day' GROUP BY kind ORDER BY kind""", (days,)).fetchall()


@router.get("/dashboard")
def dashboard(actor: Actor):
    admin(actor)
    with db() as conn:
        return {
            "accounts": conn.execute("""SELECT role, count(*) FILTER (WHERE NOT disabled) AS active,
                count(*) FILTER (WHERE disabled) AS inactive FROM accounts GROUP BY role ORDER BY role""").fetchall(),
            "courses": conn.execute("""SELECT count(*) FILTER (WHERE archived_at IS NULL) AS active,
                count(*) FILTER (WHERE archived_at IS NOT NULL) AS archived FROM courses""").fetchone(),
            "sessions": conn.execute(f"""SELECT count(*) FILTER (WHERE {LIVE}) AS live,
                count(*) FILTER (WHERE created_at>now()-interval '1 day') AS day,
                count(*) FILTER (WHERE created_at>now()-interval '7 days') AS week,
                count(DISTINCT student_id) FILTER (WHERE created_at>now()-interval '7 days') AS students_week
                FROM exams""").fetchone(),
            "turns": conn.execute("""SELECT count(*) AS week, round(avg((t.scores->>'total')::numeric),1) AS average
                FROM turns t JOIN exams e ON e.id=t.exam_id WHERE e.created_at>now()-interval '7 days'""").fetchone(),
            "questions": conn.execute("""SELECT
                count(*) FILTER (WHERE v.status='draft') AS drafts,
                count(*) FILTER (WHERE v.status='approved') AS approved,
                count(*) FILTER (WHERE p.version_id IS NOT NULL AND p.retired_at IS NULL) AS published
                FROM versions v LEFT JOIN publications p ON p.version_id=v.id""").fetchone(),
            "jobs": queue_counts(conn),
            "email": conn.execute("""SELECT count(*) FILTER (WHERE state='queued') AS queued,
                count(*) FILTER (WHERE state='failed' AND created_at>now()-interval '7 days') AS failed_week,
                count(*) FILTER (WHERE state='sent' AND sent_at>now()-interval '7 days') AS sent_week
                FROM outbox""").fetchone(),
            "latency": latency(conn, 1),
            "database_bytes": conn.execute("SELECT pg_database_size(current_database()) AS n").fetchone()["n"],
            "gpu": gpu_status(),
            "services": services(conn),
            "recent": conn.execute("""SELECT a.id,u.username,a.action,c.title AS course,a.at FROM audit a
                JOIN accounts u ON u.id=a.actor LEFT JOIN courses c ON c.id=a.course_id
                ORDER BY a.id DESC LIMIT 12""").fetchall(),
        }


@router.get("/settings")
def read_settings(actor: Actor):
    admin(actor)
    with db() as conn:
        values = effective(conn)
        values["configured_providers"] = enabled_providers()
        values["logo"] = bool(conn.execute("SELECT 1 FROM site_assets WHERE name='logo'").fetchone())
        return values


class SettingsSection(Input):
    values: dict
    password: str | None = Field(default=None, max_length=500)
    clear_password: bool = False


def check_sign_in(conn, auth):
    """Refuse a change that would leave nobody able to sign in."""
    if auth["password_login"]:
        return
    active = [name for name in enabled_providers() if auth["providers"].get(name)]
    if not active:
        raise HTTPException(409, "Keep password sign-in on until an institutional sign-in provider is enabled")
    linked = conn.execute("""SELECT 1 FROM accounts a JOIN sso_identities i ON i.actor=a.id
                             WHERE a.role='administrator' AND NOT a.disabled AND i.provider=ANY(%s) LIMIT 1""",
                          (active,)).fetchone()
    if not linked:
        raise HTTPException(409, "Link an active administrator to an enabled provider before turning off password sign-in")


@router.put("/settings/{section}")
def update_settings(section: Literal["appearance", "auth", "smtp", "email", "computation"], data: SettingsSection,
                    actor: Actor):
    admin(actor)
    try:
        value = validate(section, data.values)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    with db() as conn:
        if section == "auth":
            check_sign_in(conn, value)
        save(conn, section, value, actor["id"])
        if section == "smtp" and (data.password or data.clear_password):
            save_secret(conn, "" if data.clear_password else data.password, actor["id"])
        audit(conn, actor["id"], None, "settings.updated", section=section)
        return effective(conn)[section]


@router.post("/settings/logo")
def upload_logo(actor: Actor, file: UploadFile = File(...)):
    admin(actor)
    data = file.file.read(1024 * 1024 + 1)
    if not data or len(data) > 1024 * 1024:
        raise HTTPException(413, "Use a logo of up to 1 MiB")
    media_type = next((kind for magic, kind in LOGO_TYPES.items() if data.startswith(magic)), None)
    if media_type is None and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        media_type = "image/webp"
    if media_type is None:
        raise HTTPException(422, "Upload a PNG, WebP or JPEG image")
    with db() as conn:
        conn.execute("""INSERT INTO site_assets(name,media_type,data) VALUES ('logo',%s,%s)
                        ON CONFLICT (name) DO UPDATE SET media_type=excluded.media_type,data=excluded.data,
                        updated_at=now()""", (media_type, data))
        audit(conn, actor["id"], None, "settings.logo_updated", bytes=len(data))
    return {"ok": True}


@router.delete("/settings/logo")
def remove_logo(actor: Actor):
    admin(actor)
    with db() as conn:
        conn.execute("DELETE FROM site_assets WHERE name='logo'")
        audit(conn, actor["id"], None, "settings.logo_removed")
    return {"ok": True}


class TestEmail(Input):
    recipient: str = Field(min_length=3, max_length=254)


@router.post("/settings/smtp/test")
def test_email(data: TestEmail, actor: Actor):
    import smtplib

    from .mail import deliver
    from .settings_store import EMAIL_PATTERN

    admin(actor)
    if not EMAIL_PATTERN.fullmatch(data.recipient.strip()):
        raise HTTPException(422, "Enter a valid email address")
    with db() as conn:
        try:
            deliver(conn, data.recipient.strip(), "AIuto test message",
                    "This message confirms that AIuto can send email with the current SMTP settings.")
        except (OSError, smtplib.SMTPException, ValueError) as exc:
            raise HTTPException(502, f"The SMTP server did not accept the message: {type(exc).__name__}: {exc}"[:300]) from exc
        audit(conn, actor["id"], None, "settings.smtp_tested")
    return {"ok": True}


@router.get("/courses")
def course_records(actor: Actor):
    admin(actor)
    with db() as conn:
        return conn.execute(f"""SELECT c.id,c.title,c.owner,c.synthetic,c.archived_at,c.avatar_id,c.voice_en,c.voice_it,
            ARRAY(SELECT p.professor_id FROM course_professors p WHERE p.course_id=c.id ORDER BY 1) AS professor_ids,
            (SELECT count(*) FROM enrollments e WHERE e.course_id=c.id) AS students,
            (SELECT count(*) FROM publications p WHERE p.course_id=c.id AND p.retired_at IS NULL) AS published,
            (SELECT count(*) FROM exams e WHERE e.course_id=c.id) AS sessions,
            (SELECT count(*) FROM exams e WHERE e.course_id=c.id AND {LIVE}) AS live
            FROM courses c ORDER BY c.archived_at IS NOT NULL, lower(c.title), c.id""").fetchall()


@router.post("/courses/{cid}/restore")
def restore_course(cid: int, actor: Actor):
    admin(actor)
    with db() as conn:
        row = conn.execute("""SELECT c.id,a.disabled,a.role FROM courses c JOIN accounts a ON a.id=c.owner
                              WHERE c.id=%s AND c.archived_at IS NOT NULL FOR UPDATE OF c""", (cid,)).fetchone()
        if not row:
            raise HTTPException(404, "Archived course unavailable")
        if row["disabled"] or row["role"] != "professor":
            raise HTTPException(409, "Assign an active lead professor before restoring this course")
        conn.execute("UPDATE courses SET archived_at=NULL WHERE id=%s", (cid,))
        audit(conn, actor["id"], cid, "course.restored")
    return {"ok": True}


def course_history(conn, cid):
    counts = conn.execute("""SELECT
        (SELECT count(*) FROM exams WHERE course_id=%(id)s) AS practice_sessions,
        (SELECT count(*) FROM versions WHERE course_id=%(id)s) AS question_versions,
        (SELECT count(*) FROM sources WHERE course_id=%(id)s) AS sources,
        (SELECT count(*) FROM imports WHERE course_id=%(id)s) AS imports,
        (SELECT count(*) FROM jobs WHERE course_id=%(id)s) AS jobs""", {"id": cid}).fetchone()
    return {key: value for key, value in counts.items() if value}


@router.delete("/courses/{cid}/record")
def delete_course(cid: int, actor: Actor):
    """Permanently delete a course without content or practice history. Otherwise archive it."""
    admin(actor)
    with db() as conn:
        row = conn.execute("SELECT id,title FROM courses WHERE id=%s FOR UPDATE", (cid,)).fetchone()
        if not row:
            raise HTTPException(404, "Course unavailable")
        history = course_history(conn, cid)
        if history:
            raise HTTPException(409, "This course has content or history (" + ", ".join(
                f"{count} {kind.replace('_', ' ')}" for kind, count in history.items()) + "). Archive it instead.")
        conn.execute("UPDATE audit SET course_id=NULL WHERE course_id=%s", (cid,))
        for table in ("objectives", "topics", "years", "enrollments", "course_professors", "fixture_seeds"):
            conn.execute(f"DELETE FROM {table} WHERE course_id=%s", (cid,))
        conn.execute("DELETE FROM courses WHERE id=%s", (cid,))
        audit(conn, actor["id"], None, "course.deleted", course_id=cid, title=row["title"])
    return {"ok": True}


@router.get("/moodle")
def moodle_overview(actor: Actor):
    admin(actor)
    with db() as conn:
        return {
            "courses": conn.execute("""SELECT c.id,c.title,
                (SELECT count(*) FROM publications p JOIN versions v ON v.id=p.version_id
                 WHERE p.course_id=c.id AND p.retired_at IS NULL) AS exportable,
                (SELECT max(at) FROM audit a WHERE a.course_id=c.id AND a.action='moodle.exported') AS last_export,
                (SELECT max(at) FROM audit a WHERE a.course_id=c.id AND a.action='moodle.imported') AS last_import
                FROM courses c WHERE c.archived_at IS NULL ORDER BY lower(c.title)""").fetchall(),
            "imports": conn.execute("""SELECT i.id,i.course_id,c.title AS course,i.name,
                (i.details->>'imported')::int AS imported, jsonb_array_length(coalesce(i.details->'flagged','[]')) AS flagged,
                i.details->>'sha256' AS sha256 FROM imports i JOIN courses c ON c.id=i.course_id
                ORDER BY i.id DESC LIMIT 100""").fetchall(),
            "exports": conn.execute("""SELECT a.id,a.course_id,c.title AS course,u.username,(a.details->>'count')::int AS count,a.at
                FROM audit a JOIN accounts u ON u.id=a.actor JOIN courses c ON c.id=a.course_id
                WHERE a.action='moodle.exported' ORDER BY a.id DESC LIMIT 100""").fetchall(),
        }


def model_files():
    root = Path("/models")
    result = []
    for label, relative in MODEL_ASSETS.items():
        path = root / relative
        present = path.is_file()
        result.append({"label": label, "path": relative, "present": present,
                       "bytes": path.stat().st_size if present else None})
    return result


@router.get("/computation")
def computation(actor: Actor):
    admin(actor)
    with db() as conn:
        return {
            "gpu": gpu_status(),
            "services": services(conn),
            "models": model_files(),
            "settings": effective(conn)["computation"],
            "queue": queue_counts(conn),
            "live_sessions": conn.execute(f"SELECT count(*) AS n FROM exams WHERE {LIVE}").fetchone()["n"],
            "session_limit": 1,
            "jobs": conn.execute("""SELECT j.id,j.kind,j.state,j.priority,j.error,j.updated_at,c.title AS course,
                u.username, jsonb_array_length(j.result) AS completed,
                CASE WHEN j.kind='generate' THEN jsonb_array_length(j.payload->'kinds') ELSE 1 END AS total
                FROM jobs j JOIN accounts u ON u.id=j.actor LEFT JOIN courses c ON c.id=j.course_id
                ORDER BY (j.state IN ('queued','running')) DESC, j.id DESC LIMIT 100""").fetchall(),
        }


@router.post("/computation/jobs/{jid}/cancel")
def cancel_job(jid: int, actor: Actor):
    admin(actor)
    with db() as conn:
        row = conn.execute("""UPDATE jobs SET state='canceled',updated_at=now() WHERE id=%s
                              AND state IN ('queued','running') RETURNING id,kind,course_id""", (jid,)).fetchone()
        if not row:
            raise HTTPException(409, "Job is no longer pending")
        if row["kind"] == "avatar":
            conn.execute("UPDATE avatars SET state='failed' WHERE job_id=%s AND state='pending'", (jid,))
        audit(conn, actor["id"], row["course_id"], "job.canceled", job=jid)
    return {"ok": True}


class Priority(Input):
    priority: int = Field(ge=-10, le=10)


@router.post("/computation/jobs/{jid}/priority")
def prioritize_job(jid: int, data: Priority, actor: Actor):
    admin(actor)
    with db() as conn:
        row = conn.execute("""UPDATE jobs SET priority=%s,updated_at=now() WHERE id=%s AND state='queued'
                              RETURNING id,course_id""", (data.priority, jid)).fetchone()
        if not row:
            raise HTTPException(409, "Only queued jobs can be reprioritized")
        audit(conn, actor["id"], row["course_id"], "job.prioritized", job=jid, priority=data.priority)
    return {"ok": True}


@router.post("/computation/speech/release")
def release_speech(actor: Actor):
    """Unload the speech models from this web process. They load again on the next spoken turn."""
    from . import voice

    admin(actor)
    with db() as conn:
        if conn.execute(f"SELECT 1 FROM exams WHERE {LIVE} AND input_mode='voice'").fetchone():
            raise HTTPException(409, "A spoken session is live. Release the speech models when it ends.")
        voice.release()
        gc.collect()
        audit(conn, actor["id"], None, "computation.speech_released")
    return {"ok": True, "speech_loaded": voice.loaded()}


@router.get("/analytics/performance")
def performance(actor: Actor, days: int = 7):
    admin(actor)
    days = max(1, min(days, 90))
    with db() as conn:
        return {
            "days": days,
            "summary": latency(conn, days),
            "by_language": conn.execute("""SELECT kind,language,count(*) AS samples,
                round(percentile_cont(0.5) WITHIN GROUP (ORDER BY ms))::int AS p50,
                round(percentile_cont(0.95) WITHIN GROUP (ORDER BY ms))::int AS p95
                FROM metrics WHERE at>now()-%s*interval '1 day' AND language IS NOT NULL
                GROUP BY kind,language ORDER BY kind,language""", (days,)).fetchall(),
            "daily": conn.execute("""SELECT date_trunc('day',at)::date AS day,kind,count(*) AS samples,
                round(percentile_cont(0.5) WITHIN GROUP (ORDER BY ms))::int AS p50,
                count(*) FILTER (WHERE NOT ok) AS failures
                FROM metrics WHERE at>now()-%s*interval '1 day' GROUP BY 1,2 ORDER BY 1,2""", (days,)).fetchall(),
        }


@router.get("/analytics/usage")
def usage(actor: Actor, days: int = 30):
    admin(actor)
    days = max(1, min(days, 365))
    with db() as conn:
        return {
            "days": days,
            "daily": conn.execute("""SELECT date_trunc('day',e.created_at)::date AS day,count(DISTINCT e.id) AS sessions,
                count(DISTINCT e.student_id) AS students,count(t.attempt) AS turns
                FROM exams e LEFT JOIN turns t ON t.exam_id=e.id WHERE e.created_at>now()-%s*interval '1 day'
                GROUP BY 1 ORDER BY 1""", (days,)).fetchall(),
            "by_course": conn.execute("""SELECT c.id,c.title,count(DISTINCT e.id) AS sessions,
                count(DISTINCT e.student_id) AS students,count(t.attempt) AS turns,
                round(avg((t.scores->>'total')::numeric),1) AS average
                FROM courses c LEFT JOIN exams e ON e.course_id=c.id AND e.created_at>now()-%s*interval '1 day'
                LEFT JOIN turns t ON t.exam_id=e.id WHERE c.archived_at IS NULL
                GROUP BY c.id,c.title ORDER BY sessions DESC,lower(c.title)""", (days,)).fetchall(),
            "by_mode": conn.execute("""SELECT mode,language,input_mode,count(*) AS sessions,
                count(*) FILTER (WHERE state='finished') AS finished
                FROM exams WHERE created_at>now()-%s*interval '1 day'
                GROUP BY 1,2,3 ORDER BY 1,2,3""", (days,)).fetchall(),
            "generation": conn.execute("""SELECT state,count(*) AS jobs FROM jobs
                WHERE kind='generate' AND updated_at>now()-%s*interval '1 day' GROUP BY state ORDER BY state""",
                                       (days,)).fetchall(),
        }


@router.get("/analytics/logs")
def logs(actor: Actor, action: str = "", course: int | None = None, username: str = "", before: int | None = None,
         limit: int = 100):
    admin(actor)
    limit = max(1, min(limit, 200))
    with db() as conn:
        rows = conn.execute("""SELECT a.id,u.username,a.action,a.course_id,c.title AS course,a.details,a.at
            FROM audit a JOIN accounts u ON u.id=a.actor LEFT JOIN courses c ON c.id=a.course_id
            WHERE (%(action)s='' OR a.action LIKE %(action)s || '%%')
            AND (%(course)s::bigint IS NULL OR a.course_id=%(course)s)
            AND (%(username)s='' OR u.username=%(username)s)
            AND (%(before)s::bigint IS NULL OR a.id<%(before)s)
            ORDER BY a.id DESC LIMIT %(limit)s""",
                            {"action": action[:60], "course": course, "username": username[:160], "before": before,
                             "limit": limit}).fetchall()
        return {
            "audit": rows,
            "failed_jobs": conn.execute("""SELECT j.id,j.kind,c.title AS course,j.error,j.updated_at FROM jobs j
                LEFT JOIN courses c ON c.id=j.course_id WHERE j.state='failed' ORDER BY j.id DESC LIMIT 30""").fetchall(),
            "failed_email": conn.execute("""SELECT id,kind,error,created_at FROM outbox WHERE state='failed'
                ORDER BY id DESC LIMIT 30""").fetchall(),
            "failed_operations": conn.execute("""SELECT kind,count(*) AS failures,max(at) AS last FROM metrics
                WHERE NOT ok AND at>now()-interval '7 days' GROUP BY kind ORDER BY kind""").fetchall(),
            "retention_days": int(os.getenv("AIUTO_AUDIT_DAYS", "365")),
        }
