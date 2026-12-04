import hashlib
import re
from pathlib import Path
from typing import Annotated, Literal

from defusedxml.common import DefusedXmlException
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from psycopg import errors
from psycopg.types.json import Jsonb
from pypdf.errors import PdfReadError
from starlette.formparsers import MultiPartException

from . import moodle
from .administration import router as administration
from .admin_console import router as admin_console
from .avatars import router as avatars
from .voice_studio import router as voice_studio
from .mail import router as mail, start_sender
from .bank import insert_version, router as bank_router
from .auth import (
    account, course_access, create_session, password_hash, password_ok, require,
    same_origin, secure_cookies, token_hash,
)
from .db import audit, db
from .ingestion import REMOTE_HTML_LIMIT, UPLOAD_LIMIT, UPLOAD_MIB, extract, public_html
from .questions import Blankless, Input
from .exams import router as exams
from .live_voice import router as live_voice
from .privacy import router as privacy
from .site_config import router as site_config, settings, validate_environment
from .sso import router as sso

app = FastAPI(title="AIuto", docs_url=None, redoc_url=None, openapi_url=None)
validate_environment()  # Fail early on an invalid deployment configuration.
for router in (administration, admin_console, avatars, voice_studio, exams, live_voice, mail, privacy, site_config, sso):
    app.include_router(router)


@app.on_event("startup")
def start_background_sender():
    app.state.mail_stop = start_sender()


@app.on_event("shutdown")
def stop_background_sender():
    app.state.mail_stop.set()
Actor = Annotated[dict, Depends(account)]


SOURCE_UPLOAD = re.compile(r"/api/courses/[^/]+/sources/?")
MULTIPART_OVERHEAD = 128 * 1024


class LimitSourceUpload:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or scope["method"] != "POST"
                or not SOURCE_UPLOAD.fullmatch(scope["path"])):
            await self.app(scope, receive, send)
            return
        total = 0
        exceeded = False

        async def bounded_receive():
            nonlocal total, exceeded
            message = await receive()
            total += len(message.get("body", b""))
            if total > UPLOAD_LIMIT + MULTIPART_OVERHEAD:
                exceeded = True
                # Starlette's multipart parser closes its temporary files on this exception.
                raise MultiPartException("Request exceeds upload limit")
            return message

        async def upload_send(message):
            if exceeded:
                if message["type"] == "http.response.start":
                    response = JSONResponse({"detail": "Request exceeds upload limit"}, status_code=413)
                    await response(scope, receive, send)
                return
            await send(message)

        await self.app(scope, bounded_receive, upload_send)


app.add_middleware(LimitSourceUpload)


@app.middleware("http")
async def harden(request, call_next):
    raw_length = request.headers.get("content-length", "")
    teaching_upload = request.method == "POST" and SOURCE_UPLOAD.fullmatch(request.url.path)
    limit = UPLOAD_LIMIT if teaching_upload else REMOTE_HTML_LIMIT
    if raw_length.isdecimal() and int(raw_length) > limit + MULTIPART_OVERHEAD:
        return JSONResponse({"detail": "Request exceeds upload limit"}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
        "script-src 'self'; style-src 'self'; media-src 'self' blob:; img-src 'self' data:"
    )
    response.headers["Permissions-Policy"] = "microphone=(self), camera=()"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(_request, exc):
    return JSONResponse({"detail": "; ".join(
        ".".join(map(str, err["loc"])) + " " + err["msg"] for err in exc.errors()
    )}, status_code=422)


@app.exception_handler(errors.IntegrityError)
async def integrity_error(_request, _exc):
    return JSONResponse({"detail": "Duplicate or unavailable record"}, status_code=409)


class Login(Input):
    username: Blankless
    password: Blankless


@app.post("/api/login")
def login(data: Login, request: Request, response: Response):
    same_origin(request)
    with db() as conn:
        if not settings(conn)["password_login"]:
            raise HTTPException(403, "Password sign-in is disabled")
        actor = conn.execute("SELECT id,username,role,password_hash FROM accounts WHERE username=%s AND NOT disabled FOR UPDATE",
                             (data.username,)).fetchone()
        encoded = actor.pop("password_hash") if actor else None
        if not password_ok(data.password, encoded or "00" * 16 + "$" + "00" * 32) or not encoded:
            raise HTTPException(401, "Incorrect username or password")
        return create_session(conn, request, response, actor)


@app.get("/api/me")
def me(actor: Actor):
    return actor


@app.post("/api/logout")
def logout(request: Request, response: Response, actor: Actor):
    with db() as conn:
        conn.execute("DELETE FROM login_sessions WHERE token_hash=%s", (token_hash(request.cookies["aiuto_session"]),))
    response.delete_cookie("aiuto_session", secure=secure_cookies(), httponly=True, samesite="strict")
    return {"ok": True}


@app.get("/api/health")
def health():
    with db() as conn:
        conn.execute("SELECT version FROM migrations LIMIT 1").fetchone()
    return {"status": "ok"}


class CourseTitle(Input):
    title: Blankless
    owner: int | None = None
    professor_ids: list[int] | None = Field(default=None, max_length=100)


class Course(CourseTitle):
    synthetic: bool = False


def lock_professors(conn, ids):
    if not ids:
        return
    rows = conn.execute("""SELECT id FROM accounts WHERE id=ANY(%s) AND role='professor' AND NOT disabled
                           ORDER BY id FOR SHARE""", (sorted(ids),)).fetchall()
    if len(rows) != len(ids):
        raise HTTPException(422, "Choose active professor accounts")


def professor_ids(conn, cid):
    return [row["professor_id"] for row in conn.execute(
        "SELECT professor_id FROM course_professors WHERE course_id=%s ORDER BY professor_id", (cid,)
    )]


def set_professors(conn, cid, ids, owner):
    conn.execute("DELETE FROM course_professors WHERE course_id=%s", (cid,))
    if ids - {owner}:
        conn.execute("""INSERT INTO course_professors(course_id,professor_id)
                        SELECT %s, unnest(%s::bigint[])""", (cid, sorted(ids - {owner})))


@app.get("/api/courses")
def courses(actor: Actor):
    with db() as conn:
        if actor["role"] == "student":
            return conn.execute(
                "SELECT c.id,c.title,c.synthetic FROM courses c JOIN enrollments e ON c.id=e.course_id "
                "WHERE e.student_id=%s AND c.archived_at IS NULL ORDER BY c.id", (actor["id"],)
            ).fetchall()
        if actor["role"] == "professor":
            return conn.execute("""SELECT c.id,c.title,c.owner,c.synthetic FROM courses c
                WHERE c.archived_at IS NULL AND (c.owner=%s OR EXISTS (
                    SELECT 1 FROM course_professors p WHERE p.course_id=c.id AND p.professor_id=%s
                )) ORDER BY c.id""", (actor["id"], actor["id"])).fetchall()
        if actor["role"] == "administrator":
            return conn.execute("""SELECT c.id,c.title,c.owner,c.synthetic,c.avatar_id,c.voice_en,c.voice_it,
                ARRAY(SELECT p.professor_id FROM course_professors p WHERE p.course_id=c.id
                      ORDER BY p.professor_id) AS professor_ids
                FROM courses c WHERE c.archived_at IS NULL ORDER BY c.id""").fetchall()
        return conn.execute("SELECT id,title,owner,synthetic FROM courses WHERE archived_at IS NULL ORDER BY id").fetchall()


@app.get("/api/courses/{cid}")
def read_course(cid: int, actor: Actor):
    with db() as conn:
        course = course_access(conn, actor, cid)
        result = {key: course[key] for key in ("id", "title", "synthetic")}
        if actor["role"] != "student":
            result["owner"] = course["owner"]
        if actor["role"] == "administrator":
            result["professor_ids"] = professor_ids(conn, cid)
        return result


@app.post("/api/courses")
def add_course(data: Course, actor: Actor):
    require(actor, "professor", "administrator")
    ids = set(data.professor_ids or [])
    if actor["role"] == "professor":
        if ids:
            require(actor, "administrator")
        owner = actor["id"]
    else:
        owner = data.owner
    if owner is None:
        raise HTTPException(422, "Choose a lead professor")
    with db() as conn:
        lock_professors(conn, ids | {owner})
        row = conn.execute("""INSERT INTO courses(title,owner,synthetic) VALUES (%s,%s,%s)
                              RETURNING id,title,owner,synthetic""",
                           (data.title, owner, data.synthetic)).fetchone()
        set_professors(conn, row["id"], ids, owner)
        audit(conn, actor["id"], row["id"], "course.created", owner=owner, professor_ids=sorted(ids - {owner}))
        return row


@app.put("/api/courses/{cid}")
def rename_course(cid: int, data: CourseTitle, actor: Actor):
    assignments = data.owner is not None or data.professor_ids is not None
    if assignments:
        require(actor, "administrator")
    ids = set(data.professor_ids or [])
    with db() as conn:
        lock_professors(conn, ids | ({data.owner} if data.owner is not None else set()))
        old = course_access(conn, actor, cid, write=True)
        owner = old["owner"] if data.owner is None else data.owner
        row = conn.execute("""UPDATE courses SET title=%s,owner=%s WHERE id=%s
                              RETURNING id,title,owner,synthetic""", (data.title, owner, cid)).fetchone()
        if assignments:
            if data.professor_ids is None:
                conn.execute("DELETE FROM course_professors WHERE course_id=%s AND professor_id=%s", (cid, owner))
            else:
                set_professors(conn, cid, ids, owner)
            audit(conn, actor["id"], cid, "course.professors_updated", owner=owner,
                  professor_ids=professor_ids(conn, cid))
        if old["title"] != data.title:
            audit(conn, actor["id"], cid, "course.renamed", previous=old["title"], title=data.title)
        return row


@app.delete("/api/courses/{cid}")
def archive_course(cid: int, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        if conn.execute("""SELECT 1 FROM exams WHERE course_id=%s
                           AND state NOT IN ('finished','stopped','error')""", (cid,)).fetchone():
            raise HTTPException(409, "End the active practice session before archiving this course")
        conn.execute("UPDATE courses SET archived_at=now() WHERE id=%s", (cid,))
        audit(conn, actor["id"], cid, "course.archived")
    return {"ok": True}


class Enrollment(Input):
    username: Blankless


@app.post("/api/courses/{cid}/enrollments")
def enroll(cid: int, data: Enrollment, actor: Actor):
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        student = conn.execute("SELECT id FROM accounts WHERE username=%s AND role='student' AND NOT disabled",
                               (data.username,)).fetchone()
        if not student:
            raise HTTPException(404, "Student unavailable")
        conn.execute("INSERT INTO enrollments VALUES (%s,%s) ON CONFLICT DO NOTHING", (cid, student["id"]))
        audit(conn, actor["id"], cid, "course.enrolled", student=student["id"])
    return {"ok": True}


class Structure(Input):
    text: Blankless
    parent: int | None = None


STRUCTURE = {
    "years": ("INSERT INTO years(course_id,label) VALUES (%s,%s) RETURNING *", False),
    "topics": ("INSERT INTO topics(course_id,label,year_id) VALUES (%s,%s,%s) RETURNING *", True),
    "objectives": ("INSERT INTO objectives(course_id,description,topic_id) VALUES (%s,%s,%s) RETURNING *", True),
}


@app.post("/api/courses/{cid}/structure/{kind}")
def structure(cid: int, kind: Literal["years", "topics", "objectives"], data: Structure, actor: Actor):
    sql, parent = STRUCTURE[kind]
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        if parent and data.parent is None:
            raise HTTPException(422, "Choose the parent record")
        args = (cid, data.text, data.parent) if parent else (cid, data.text)
        row = conn.execute(sql, args).fetchone()
        audit(conn, actor["id"], cid, kind + ".created", record=row["id"])
        return row


class StructureLabel(Input):
    text: Blankless


STRUCTURE_UPDATES = {
    "years": "UPDATE years SET label=%s WHERE course_id=%s AND id=%s RETURNING *",
    "topics": "UPDATE topics SET label=%s WHERE course_id=%s AND id=%s RETURNING *",
    "objectives": "UPDATE objectives SET description=%s WHERE course_id=%s AND id=%s RETURNING *",
}


@app.put("/api/courses/{cid}/structure/{kind}/{rid}")
def rename_structure(cid: int, kind: Literal["years", "topics", "objectives"], rid: int, data: StructureLabel, actor: Actor):
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        row = conn.execute(STRUCTURE_UPDATES[kind], (data.text, cid, rid)).fetchone()
        if not row:
            raise HTTPException(404, "Academic record unavailable")
        audit(conn, actor["id"], cid, kind + ".updated", record=rid, text=data.text)
    return row


class Mapping(Input):
    source_ids: list[int]


@app.put("/api/courses/{cid}/objectives/{oid}/sources")
def map_sources(cid: int, oid: int, data: Mapping, actor: Actor):
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        if not conn.execute("SELECT 1 FROM objectives WHERE course_id=%s AND id=%s FOR UPDATE",
                            (cid, oid)).fetchone():
            raise HTTPException(404, "Objective unavailable")
        conn.execute("DELETE FROM objective_sources WHERE course_id=%s AND objective_id=%s", (cid, oid))
        for sid in set(data.source_ids):
            conn.execute("INSERT INTO objective_sources VALUES (%s,%s,%s)", (cid, oid, sid))
        audit(conn, actor["id"], cid, "objective.mapped", objective=oid, sources=data.source_ids)
    return {"ok": True}


def save_source(conn, actor, cid, title, provenance, kind, raw, scope_only, body=None):
    body = extract(raw, kind) if body is None else body
    row = conn.execute("""INSERT INTO sources(course_id,title,provenance,kind,sha256,body,scope_only)
                          VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                       (cid, title, provenance, kind, hashlib.sha256(raw).hexdigest(), body, scope_only)).fetchone()
    audit(conn, actor["id"], cid, "source.imported", source=row["id"])
    return row


class UrlSource(Input):
    title: Blankless
    url: Blankless
    scope_only: bool = True


@app.post("/api/courses/{cid}/sources/url")
def url_source(cid: int, data: UrlSource, actor: Actor):
    with db() as conn:
        course_access(conn, actor, cid, write=True)
    try:
        raw, url = public_html(data.url)
        with db() as conn:
            course_access(conn, actor, cid, write=True)
            return save_source(conn, actor, cid, data.title, url, "html", raw, data.scope_only)
    except (ValueError, OSError) as exc:
        raise HTTPException(422, f"Source unavailable: {exc}") from exc


@app.post("/api/courses/{cid}/sources")
def source_file(cid: int, actor: Actor, file: UploadFile = File(...), scope_only: bool = Form(False),
                language: Literal["en", "it"] = Form("en")):
    with db() as conn:
        course_access(conn, actor, cid, write=True)
    filename = Path(file.filename or "untitled").name
    kind = {".pdf": "pdf", ".txt": "text", ".md": "markdown", ".html": "html", ".xml": "xml"}.get(
        Path(filename).suffix.lower()
    )
    if kind is None:
        raise HTTPException(422, "Upload PDF, text, Markdown, HTML or Moodle XML")
    if file.size is not None and file.size > UPLOAD_LIMIT:
        raise HTTPException(413, f"File exceeds the {UPLOAD_MIB} MiB upload limit")
    raw = file.file.read(UPLOAD_LIMIT + 1)
    if len(raw) > UPLOAD_LIMIT:
        raise HTTPException(413, f"File exceeds the {UPLOAD_MIB} MiB upload limit")
    # Parse outside the course transaction so a long PDF does not hold the course row lock.
    try:
        if kind != "xml":
            body = extract(raw, kind)
        else:
            items, flagged = moodle.imported(raw, language)
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "Could not read the file: text must be UTF-8 encoded") from exc
    except (ValueError, PdfReadError, DefusedXmlException, moodle.ET.ParseError) as exc:
        raise HTTPException(422, "Could not read the file: " + str(exc)) from exc
    with db() as conn:
        course_access(conn, actor, cid, write=True)
        if kind != "xml":
            return save_source(conn, actor, cid, filename, filename, kind, raw, scope_only, body)
        for item in items:
            insert_version(conn, actor["id"], cid, item, None)
        metadata = {"imported": len(items), "flagged": flagged, "sha256": hashlib.sha256(raw).hexdigest()}
        conn.execute("INSERT INTO imports(course_id,name,kind,details) VALUES (%s,%s,'moodle',%s)",
                     (cid, filename, Jsonb(metadata)))
        audit(conn, actor["id"], cid, "moodle.imported", filename=filename, count=len(items), flagged=len(flagged))
        return metadata


@app.get("/api/courses/{cid}/dashboard")
def dashboard(cid: int, actor: Actor):
    require(actor, "administrator", "professor", "auditor")
    with db() as conn:
        course_access(conn, actor, cid)
        return {
            "years": conn.execute("SELECT * FROM years WHERE course_id=%s ORDER BY id", (cid,)).fetchall(),
            "topics": conn.execute("SELECT * FROM topics WHERE course_id=%s ORDER BY id", (cid,)).fetchall(),
            "objectives": conn.execute("""SELECT o.*, ARRAY(SELECT source_id FROM objective_sources WHERE objective_id=o.id)
                                AS source_ids, (SELECT count(*) FROM versions v JOIN publications p ON v.id=p.version_id
                                WHERE v.objective_id=o.id AND p.retired_at IS NULL) AS published
                                FROM objectives o WHERE o.course_id=%s ORDER BY o.id""", (cid,)).fetchall(),
            "sources": conn.execute("""SELECT id,title,provenance,kind,sha256,scope_only,created_at
                                    FROM sources WHERE course_id=%s ORDER BY id""", (cid,)).fetchall(),
            "imports": conn.execute("SELECT * FROM imports WHERE course_id=%s ORDER BY id DESC", (cid,)).fetchall(),
            "versions": conn.execute("""SELECT v.*,p.published_at,p.retired_at FROM versions v
                                    LEFT JOIN publications p ON p.version_id=v.id WHERE v.course_id=%s
                                    ORDER BY v.id DESC""", (cid,)).fetchall(),
            "jobs": conn.execute("""SELECT id,kind,state,result,error,updated_at FROM jobs WHERE course_id=%s
                                AND kind='generate' ORDER BY id DESC LIMIT 50""", (cid,)).fetchall(),
            "analytics": conn.execute("""SELECT e.mode,e.language,e.state,count(DISTINCT e.id) AS sessions,
                                     count(t.attempt) AS turns, round(avg((t.scores->>'total')::int),1) AS average
                                     FROM exams e LEFT JOIN turns t ON t.exam_id=e.id WHERE e.course_id=%s
                                     GROUP BY e.mode,e.language,e.state ORDER BY e.mode,e.language,e.state""", (cid,)).fetchall(),
            "audit": conn.execute("""SELECT a.id,u.username,a.action,a.details,a.at FROM audit a JOIN accounts u ON a.actor=u.id
                                  WHERE a.course_id=%s ORDER BY a.id DESC LIMIT 50""", (cid,)).fetchall(),
        }


@app.get("/api/courses/{cid}/sources/{sid}")
def source_detail(cid: int, sid: int, actor: Actor):
    require(actor, "administrator", "professor", "auditor")
    with db() as conn:
        course_access(conn, actor, cid)
        row = conn.execute("SELECT * FROM sources WHERE course_id=%s AND id=%s", (cid, sid)).fetchone()
        if not row:
            raise HTTPException(404, "Source unavailable")
        return row



app.include_router(bank_router)
site = Path("site")
if site.is_dir():
    app.mount("/assets", StaticFiles(directory=site / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(site / "index.html")
