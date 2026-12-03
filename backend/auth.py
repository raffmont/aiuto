import hashlib
import hmac
import os
import secrets

from fastapi import HTTPException, Request

from .db import db

ROLES = ("administrator", "professor", "student", "auditor")


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000)
    return salt + "$" + digest.hex()


def password_ok(password, encoded):
    salt = encoded.split("$", 1)[0]
    return hmac.compare_digest(password_hash(password, salt), encoded)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def allowed_origins():
    """Exact browser origins from the comma-separated AIUTO_ORIGIN. The first is the primary one."""
    value = os.getenv("AIUTO_ORIGIN", "http://localhost:8780")
    return [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]


def primary_origin():
    origins = allowed_origins()
    return origins[0] if origins else "http://localhost:8780"


def same_origin(request):
    origin = request.headers.get("origin")
    if origin not in allowed_origins():
        raise HTTPException(403, "Invalid request origin")


def secure_cookies():
    return primary_origin().startswith("https://")


def password_login_enabled():
    return os.getenv("AIUTO_PASSWORD_LOGIN", "true").lower() == "true"


def create_session(conn, request, response, actor):
    old_token = request.cookies.get("aiuto_session")
    if old_token:
        conn.execute("DELETE FROM login_sessions WHERE token_hash=%s", (token_hash(old_token),))
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    conn.execute("INSERT INTO login_sessions(token_hash,csrf,actor) VALUES (%s,%s,%s)",
                 (token_hash(token), csrf, actor["id"]))
    response.set_cookie("aiuto_session", token, httponly=True, samesite="strict", max_age=43200,
                        secure=secure_cookies())
    return dict(actor, csrf=csrf)


def account(request: Request):
    token = request.cookies.get("aiuto_session", "")
    if not token:
        raise HTTPException(401, "Sign in first")
    with db() as conn:
        actor = conn.execute(
            """SELECT a.id,a.username,a.role,s.csrf FROM accounts a JOIN login_sessions s ON a.id=s.actor
               WHERE s.token_hash=%s AND s.expires_at>now() AND NOT a.disabled""",
            (token_hash(token),),
        ).fetchone()
    if actor is None:
        raise HTTPException(401, "Session expired")
    if request.method not in {"GET", "HEAD"}:
        same_origin(request)
        if not hmac.compare_digest(actor["csrf"], request.headers.get("x-csrf-token", "")):
            raise HTTPException(403, "Invalid request token")
    return actor


def require(actor, *roles):
    if actor["role"] not in roles:
        raise HTTPException(403, "Role not allowed")


def course_access(conn, actor, course_id, *, write=False, lock=False):
    role = actor["role"]
    if write:
        require(actor, "administrator", "professor")
    sql = "SELECT * FROM courses WHERE id=%s AND archived_at IS NULL"
    if write:
        sql += " FOR NO KEY UPDATE"
    elif lock:
        sql += " FOR SHARE"
    row = conn.execute(sql, (course_id,)).fetchone()
    if row and role == "professor" and row["owner"] != actor["id"]:
        if not conn.execute("SELECT 1 FROM course_professors WHERE course_id=%s AND professor_id=%s",
                            (course_id, actor["id"])).fetchone():
            row = None
    if row and role == "student":
        if not conn.execute("SELECT 1 FROM enrollments WHERE course_id=%s AND student_id=%s",
                            (course_id, actor["id"])).fetchone():
            row = None
    if row is None:
        raise HTTPException(404, "Course unavailable")
    return row
