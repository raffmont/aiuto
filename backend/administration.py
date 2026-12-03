from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AfterValidator, Field, StringConstraints

from .auth import account, password_hash, require, token_hash
from .db import audit, db
from .questions import Blankless, Input
from .settings_store import EMAIL_PATTERN

router = APIRouter(prefix="/api/accounts")
Actor = Annotated[dict, Depends(account)]
Role = Literal["administrator", "professor", "student", "auditor"]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
ACCOUNT_FIELDS = "id,username,display_name,email,role,disabled"


def email_address(value):
    if value is not None and not EMAIL_PATTERN.fullmatch(value):
        raise ValueError("Enter a valid email address")
    return value


Email = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254), AfterValidator(email_address)]


class NewAccount(Input):
    username: Blankless
    display_name: DisplayName | None = None
    email: Email | None = None
    password: Blankless | None = None
    role: Role
    invite: bool = False


class AccountUpdate(Input):
    username: Blankless
    display_name: DisplayName | None = None
    email: Email | None = None
    role: Role
    password: Blankless | None = None
    disabled: bool | None = None


def encode_password(password):
    if password is None:
        return None
    if len(password) < 14:
        raise HTTPException(422, "Use at least 14 characters")
    return password_hash(password)


@router.get("")
def accounts(actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        return conn.execute(f"SELECT {ACCOUNT_FIELDS} FROM accounts ORDER BY username").fetchall()


@router.post("")
def create_account(data: NewAccount, actor: Actor):
    require(actor, "administrator")
    from .mail import invite

    encoded = encode_password(data.password)
    with db() as conn:
        row = conn.execute(f"""INSERT INTO accounts(username,display_name,email,password_hash,role) VALUES (%s,%s,%s,%s,%s)
                               RETURNING {ACCOUNT_FIELDS}""",
                           (data.username, data.display_name, data.email, encoded, data.role)).fetchone()
        audit(conn, actor["id"], None, "account.created", account_id=row["id"])
        if data.invite:
            invite(conn, row, actor["id"])
    return row


def get_account(conn, uid, *, lock=False):
    sql = f"SELECT {ACCOUNT_FIELDS} FROM accounts WHERE id=%s"
    row = conn.execute(sql + (" FOR UPDATE" if lock else ""), (uid,)).fetchone()
    if not row:
        raise HTTPException(404, "Account unavailable")
    return row


@router.get("/{uid}")
def read_account(uid: int, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        return get_account(conn, uid)


def update_account(conn, actor, old, username, display_name, role, disabled, encoded=None, keep_session="", email=None):
    uid = old["id"]
    role_changed = old["role"] != role
    if uid == actor["id"] and (role_changed or disabled):
        raise HTTPException(409, "You cannot deactivate your own account or change its role")
    if old["role"] == "professor" and (role_changed or disabled):
        if conn.execute("SELECT 1 FROM courses WHERE owner=%s AND archived_at IS NULL", (uid,)).fetchone():
            raise HTTPException(409, "Assign another lead professor to this account’s active courses first")
    if old["role"] == "student" and (role_changed or disabled):
        if conn.execute("""SELECT 1 FROM exams WHERE student_id=%s
                           AND state NOT IN ('finished','stopped','error')""", (uid,)).fetchone():
            raise HTTPException(409, "End this account’s active practice session first")
    if old["role"] == "professor" and (role_changed or disabled):
        conn.execute("DELETE FROM course_professors WHERE professor_id=%s", (uid,))
    if old["role"] == "student" and role_changed:
        conn.execute("DELETE FROM enrollments WHERE student_id=%s", (uid,))
    if disabled or role_changed or encoded is not None:
        conn.execute("DELETE FROM login_sessions WHERE actor=%s AND token_hash<>%s", (uid, keep_session))
    email = old.get("email") if email is None else (email or None)
    return conn.execute(f"""UPDATE accounts
                            SET username=%s, display_name=%s, email=%s, role=%s, disabled=%s,
                                password_hash=coalesce(%s,password_hash)
                            WHERE id=%s RETURNING {ACCOUNT_FIELDS}""",
                        (username, display_name, email, role, disabled, encoded, uid)).fetchone()


@router.put("/{uid}")
def edit_account(uid: int, data: AccountUpdate, actor: Actor, request: Request):
    require(actor, "administrator")
    encoded = encode_password(data.password)
    with db() as conn:
        old = get_account(conn, uid, lock=True)
        disabled = old["disabled"] if data.disabled is None else data.disabled
        keep_session = token_hash(request.cookies["aiuto_session"]) if uid == actor["id"] else ""
        name = data.display_name if "display_name" in data.model_fields_set else old["display_name"]
        email = (data.email or "") if "email" in data.model_fields_set else None
        row = update_account(conn, actor, old, data.username, name, data.role, disabled, encoded, keep_session, email)
        audit(conn, actor["id"], None, "account.updated", account_id=uid, role=row["role"], disabled=row["disabled"])
        return row


@router.delete("/{uid}")
def deactivate_account(uid: int, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        old = get_account(conn, uid, lock=True)
        if not old["disabled"]:
            update_account(conn, actor, old, old["username"], old["display_name"], old["role"], True)
            audit(conn, actor["id"], None, "account.deactivated", account_id=uid)
        return {"ok": True}


@router.post("/{uid}/invite")
def send_invitation(uid: int, actor: Actor):
    from .mail import invite

    require(actor, "administrator")
    with db() as conn:
        row = get_account(conn, uid, lock=True)
        if row["disabled"]:
            raise HTTPException(409, "Reactivate the account first")
        invite(conn, row, actor["id"])
    return {"ok": True}


def account_history(conn, uid):
    """Records that keep an account from being deleted, by kind."""
    counts = conn.execute("""SELECT
        (SELECT count(*) FROM audit WHERE actor=%(id)s) AS actions,
        (SELECT count(*) FROM exams WHERE student_id=%(id)s) AS practice_sessions,
        (SELECT count(*) FROM jobs WHERE actor=%(id)s) AS jobs,
        (SELECT count(*) FROM courses WHERE owner=%(id)s) AS led_courses""", {"id": uid}).fetchone()
    return {key: value for key, value in counts.items() if value}


@router.delete("/{uid}/record")
def delete_account(uid: int, actor: Actor):
    """Permanently delete an account that has no history. Otherwise the caller should deactivate it."""
    require(actor, "administrator")
    if uid == actor["id"]:
        raise HTTPException(409, "You cannot delete your own account")
    with db() as conn:
        old = get_account(conn, uid, lock=True)
        history = account_history(conn, uid)
        if history:
            raise HTTPException(409, "This account has recorded activity (" + ", ".join(
                f"{count} {kind.replace('_', ' ')}" for kind, count in history.items()) + "). Deactivate it instead.")
        for sql in ("DELETE FROM login_sessions WHERE actor=%s", "DELETE FROM enrollments WHERE student_id=%s",
                    "DELETE FROM course_professors WHERE professor_id=%s"):
            conn.execute(sql, (uid,))
        conn.execute("DELETE FROM accounts WHERE id=%s", (uid,))
        audit(conn, actor["id"], None, "account.deleted", account_id=uid, username=old["username"], role=old["role"])
    return {"ok": True}


class CourseLinks(Input):
    course_ids: list[int] = Field(max_length=500)


@router.get("/{uid}/courses")
def account_courses(uid: int, actor: Actor):
    require(actor, "administrator")
    with db() as conn:
        row = get_account(conn, uid)
        if row["role"] == "student":
            ids = [r["course_id"] for r in conn.execute(
                "SELECT course_id FROM enrollments WHERE student_id=%s ORDER BY course_id", (uid,))]
            return {"role": "student", "course_ids": ids, "led_course_ids": []}
        if row["role"] == "professor":
            ids = [r["course_id"] for r in conn.execute(
                "SELECT course_id FROM course_professors WHERE professor_id=%s ORDER BY course_id", (uid,))]
            led = [r["id"] for r in conn.execute(
                "SELECT id FROM courses WHERE owner=%s AND archived_at IS NULL ORDER BY id", (uid,))]
            return {"role": "professor", "course_ids": ids, "led_course_ids": led}
        return {"role": row["role"], "course_ids": [], "led_course_ids": []}


@router.put("/{uid}/courses")
def link_courses(uid: int, data: CourseLinks, actor: Actor):
    """Set a student's enrollments or a professor's additional teaching assignments."""
    require(actor, "administrator")
    ids = sorted(set(data.course_ids))
    with db() as conn:
        row = get_account(conn, uid, lock=True)
        if row["disabled"] or row["role"] not in {"student", "professor"}:
            raise HTTPException(409, "Only active students and professors can be linked to courses")
        found = conn.execute("""SELECT id FROM courses WHERE id=ANY(%s) AND archived_at IS NULL
                                ORDER BY id FOR SHARE""", (ids,)).fetchall()
        if len(found) != len(ids):
            raise HTTPException(422, "Choose active courses")
        if row["role"] == "student":
            if conn.execute("""SELECT 1 FROM exams WHERE student_id=%s AND course_id<>ALL(%s)
                               AND state NOT IN ('finished','stopped','error')""", (uid, ids)).fetchone():
                raise HTTPException(409, "End this student’s active practice session before removing that course")
            conn.execute("DELETE FROM enrollments WHERE student_id=%s AND course_id<>ALL(%s)", (uid, ids))
            conn.execute("""INSERT INTO enrollments(course_id,student_id) SELECT unnest(%s::bigint[]),%s
                            ON CONFLICT DO NOTHING""", (ids, uid))
        else:
            led = {r["id"] for r in conn.execute("SELECT id FROM courses WHERE owner=%s", (uid,))}
            extra = [cid for cid in ids if cid not in led]
            conn.execute("DELETE FROM course_professors WHERE professor_id=%s AND course_id<>ALL(%s)", (uid, extra))
            conn.execute("""INSERT INTO course_professors(course_id,professor_id) SELECT unnest(%s::bigint[]),%s
                            ON CONFLICT DO NOTHING""", (extra, uid))
        audit(conn, actor["id"], None, "account.courses_updated", account_id=uid, course_ids=ids)
    return account_courses(uid, actor)
