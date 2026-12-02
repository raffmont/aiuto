from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import StringConstraints

from .auth import account, password_hash, require, token_hash
from .db import audit, db
from .questions import Blankless, Input

router = APIRouter(prefix="/api/accounts")
Actor = Annotated[dict, Depends(account)]
Role = Literal["administrator", "professor", "student", "auditor"]
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
ACCOUNT_FIELDS = "id,username,display_name,role,disabled"


class NewAccount(Input):
    username: Blankless
    display_name: DisplayName | None = None
    password: Blankless | None = None
    role: Role


class AccountUpdate(Input):
    username: Blankless
    display_name: DisplayName | None = None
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
    encoded = encode_password(data.password)
    with db() as conn:
        row = conn.execute(f"""INSERT INTO accounts(username,display_name,password_hash,role) VALUES (%s,%s,%s,%s)
                               RETURNING {ACCOUNT_FIELDS}""",
                           (data.username, data.display_name, encoded, data.role)).fetchone()
        audit(conn, actor["id"], None, "account.created", account_id=row["id"])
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


def update_account(conn, actor, old, username, display_name, role, disabled, encoded=None, keep_session=""):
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
    return conn.execute(f"""UPDATE accounts
                            SET username=%s, display_name=%s, role=%s, disabled=%s, password_hash=coalesce(%s,password_hash)
                            WHERE id=%s RETURNING {ACCOUNT_FIELDS}""",
                        (username, display_name, role, disabled, encoded, uid)).fetchone()


@router.put("/{uid}")
def edit_account(uid: int, data: AccountUpdate, actor: Actor, request: Request):
    require(actor, "administrator")
    encoded = encode_password(data.password)
    with db() as conn:
        old = get_account(conn, uid, lock=True)
        disabled = old["disabled"] if data.disabled is None else data.disabled
        keep_session = token_hash(request.cookies["aiuto_session"]) if uid == actor["id"] else ""
        name = data.display_name if "display_name" in data.model_fields_set else old["display_name"]
        row = update_account(conn, actor, old, data.username, name, data.role, disabled, encoded, keep_session)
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
