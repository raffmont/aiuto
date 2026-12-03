"""Outgoing email: password reset, account invitations and staff notifications.

Messages are queued in the outbox table and sent by one background thread in the web service, which is the
only application container with outbound network access. The body, which can contain a one-time link, is
cleared once a message is sent or finally fails.
"""
import logging
import secrets
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from .auth import primary_origin, same_origin, token_hash
from .db import audit, db
from .questions import Blankless, Input
from .settings_store import effective, smtp_password

router = APIRouter(prefix="/api/password")
logger = logging.getLogger(__name__)
SENDER_LOCK = 506795
MAX_ATTEMPTS = 5
RESET_HOURS = 1
INVITE_DAYS = 7


def email_settings(conn):
    values = effective(conn)
    return values["smtp"], values["email"]


def deliver(conn, recipient, subject, body):
    """Send one message synchronously. Raises OSError or smtplib.SMTPException on failure."""
    smtp, _ = email_settings(conn)
    if not smtp["enabled"]:
        raise smtplib.SMTPException("Email is disabled in Settings")
    password = smtp_password(conn)
    message = EmailMessage()
    message["From"] = formataddr((smtp["from_name"] or effective(conn)["appearance"]["name"], smtp["from_address"]))
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)
    context = ssl.create_default_context()
    if smtp["security"] == "tls":
        client = smtplib.SMTP_SSL(smtp["host"], smtp["port"], timeout=15, context=context)
    else:
        client = smtplib.SMTP(smtp["host"], smtp["port"], timeout=15)
    with client:
        if smtp["security"] == "starttls":
            client.starttls(context=context)
        if smtp["username"]:
            client.login(smtp["username"], password)
        client.send_message(message)


def enqueue(conn, kind, recipient, subject, body):
    conn.execute("INSERT INTO outbox(kind,recipient,subject,body) VALUES (%s,%s,%s,%s)",
                 (kind, recipient, subject, body))


def send_pending(limit=10):
    with db() as conn:
        if not conn.execute("SELECT pg_try_advisory_xact_lock(%s) AS locked", (SENDER_LOCK,)).fetchone()["locked"]:
            return 0
        smtp, _ = email_settings(conn)
        if not smtp["enabled"]:
            return 0
        rows = conn.execute("""SELECT id,recipient,subject,body,attempts FROM outbox WHERE state='queued'
                               ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED""", (limit,)).fetchall()
        for row in rows:
            try:
                deliver(conn, row["recipient"], row["subject"], row["body"] or "")
                conn.execute("UPDATE outbox SET state='sent',body=NULL,sent_at=now(),error=NULL WHERE id=%s", (row["id"],))
            except (OSError, smtplib.SMTPException, ValueError) as exc:
                attempts = row["attempts"] + 1
                final = attempts >= MAX_ATTEMPTS
                conn.execute("""UPDATE outbox SET attempts=%s,error=%s,state=%s,
                                body=CASE WHEN %s THEN NULL ELSE body END WHERE id=%s""",
                             (attempts, (type(exc).__name__ + ": " + str(exc))[:300], "failed" if final else "queued",
                              final, row["id"]))
                logger.warning("Email %s failed (%s)", row["id"], type(exc).__name__)
                break
        return len(rows)


def sender_loop(stop: threading.Event):
    while not stop.is_set():
        try:
            send_pending()
        except Exception as exc:  # Keep the sender alive across transient database errors.
            logger.warning("Email sender error (%s)", type(exc).__name__)
        stop.wait(5)


def start_sender():
    stop = threading.Event()
    thread = threading.Thread(target=sender_loop, args=(stop,), name="aiuto-mail", daemon=True)
    thread.start()
    return stop


def new_token(conn, account_id, purpose):
    token = secrets.token_urlsafe(32)
    lifetime = f"{RESET_HOURS} hours" if purpose == "reset" else f"{INVITE_DAYS} days"
    conn.execute("""INSERT INTO account_tokens(token_hash,account_id,purpose,expires_at)
                    VALUES (%s,%s,%s,now()+%s::interval)""", (token_hash(token), account_id, purpose, lifetime))
    return token


def site_name(conn):
    return effective(conn)["appearance"]["name"]


def invite(conn, account, actor_id):
    smtp, email = email_settings(conn)
    if not (smtp["enabled"] and email["invitations"]):
        raise HTTPException(409, "Enable SMTP and invitations in Settings first")
    if not account.get("email"):
        raise HTTPException(422, "Add an email address to the account first")
    conn.execute("DELETE FROM account_tokens WHERE account_id=%s AND purpose='invite' AND used_at IS NULL",
                 (account["id"],))
    token = new_token(conn, account["id"], "invite")
    name = site_name(conn)
    enqueue(conn, "invite", account["email"], f"Your {name} account", (
        f"An account named {account['username']} was created for you on {name}.\n\n"
        f"Set your password within {INVITE_DAYS} days:\n{primary_origin()}/#invite={token}\n\n"
        "If you did not expect this message, ignore it."))
    audit(conn, actor_id, None, "account.invited", account_id=account["id"])


def notify(conn, account_id, subject, body):
    """Queue a staff notification if email notifications are enabled and the account has an address."""
    smtp, email = email_settings(conn)
    if not (smtp["enabled"] and email["notifications"]):
        return
    row = conn.execute("SELECT email FROM accounts WHERE id=%s AND NOT disabled AND email IS NOT NULL",
                       (account_id,)).fetchone()
    if row:
        enqueue(conn, "notification", row["email"], f"{site_name(conn)}: {subject}",
                body + f"\n\n{primary_origin()}/")


class Forgot(Input):
    login: Blankless = Field(max_length=254)


@router.post("/forgot")
def forgot(data: Forgot, request: Request):
    same_origin(request)
    with db() as conn:
        values = effective(conn)
        if not (values["smtp"]["enabled"] and values["email"]["password_reset"] and values["auth"]["password_login"]):
            raise HTTPException(404, "Password reset by email is not available")
        row = conn.execute("""SELECT id,email FROM accounts WHERE NOT disabled AND email IS NOT NULL
                              AND (username=%s OR lower(email)=lower(%s)) FOR UPDATE""",
                           (data.login, data.login)).fetchone()
        recent = row and conn.execute("""SELECT count(*) AS n FROM account_tokens WHERE account_id=%s
                                         AND purpose='reset' AND created_at>now()-interval '1 hour'""",
                                      (row["id"],)).fetchone()["n"]
        if row and recent < 3:
            token = new_token(conn, row["id"], "reset")
            name = site_name(conn)
            enqueue(conn, "reset", row["email"], f"Reset your {name} password", (
                f"Someone asked to reset the password of your {name} account.\n\n"
                f"Choose a new password within {RESET_HOURS} hour:\n{primary_origin()}/#reset={token}\n\n"
                "If you did not ask for this, ignore this message. Your password stays the same."))
    # The same answer whether or not the account exists.
    return {"ok": True, "message": "If the account has an email address, a reset link is on its way."}


class Reset(Input):
    token: Blankless = Field(max_length=128)
    password: Blankless


@router.post("/reset")
def reset(data: Reset, request: Request):
    from .administration import encode_password

    same_origin(request)
    encoded = encode_password(data.password)
    with db() as conn:
        row = conn.execute("""SELECT t.account_id,t.purpose FROM account_tokens t JOIN accounts a ON a.id=t.account_id
                              WHERE t.token_hash=%s AND t.used_at IS NULL AND t.expires_at>now() AND NOT a.disabled
                              FOR UPDATE OF t""", (token_hash(data.token),)).fetchone()
        if not row:
            raise HTTPException(410, "This link has expired or was already used. Ask for a new one.")
        conn.execute("UPDATE accounts SET password_hash=%s WHERE id=%s", (encoded, row["account_id"]))
        conn.execute("UPDATE account_tokens SET used_at=now() WHERE token_hash=%s", (token_hash(data.token),))
        conn.execute("DELETE FROM account_tokens WHERE account_id=%s AND used_at IS NULL", (row["account_id"],))
        conn.execute("DELETE FROM login_sessions WHERE actor=%s", (row["account_id"],))
        audit(conn, row["account_id"], None, "account.password_set", purpose=row["purpose"])
    return {"ok": True}
