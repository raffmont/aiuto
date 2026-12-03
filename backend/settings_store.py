"""Administrator-editable settings stored in PostgreSQL, layered over the deployment environment.

Deployment secrets (database password, SSO client secrets) stay in the environment. The SMTP password is
the only secret kept in the database, encrypted with a key derived from AIUTO_DB_PASSWORD, and it is never
returned by the API.
"""
import base64
import os
import re

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from psycopg.types.json import Jsonb

THEMES = ("parthenope", "classic", "high-contrast")
SMTP_SECURITY = ("starttls", "tls", "none")
EMAIL_PATTERN = re.compile(r"[^@\s]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
HOST_PATTERN = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")


def environment_defaults():
    return {
        "appearance": {
            "theme": os.getenv("AIUTO_THEME", "parthenope"),
            "name": os.getenv("AIUTO_BRAND_NAME", "AIuto").strip()[:60] or "AIuto",
            "tagline": os.getenv("AIUTO_TAGLINE", "Practice for your next assessment.").strip()[:160],
        },
        "auth": {
            "password_login": os.getenv("AIUTO_PASSWORD_LOGIN", "true").lower() == "true",
            "providers": {"microsoft": True, "google": True},
        },
        "smtp": {"enabled": False, "host": "", "port": 587, "security": "starttls", "username": "",
                 "from_address": "", "from_name": ""},
        "email": {"password_reset": True, "invitations": True, "notifications": True},
        "computation": {"queue_paused": False, "avatar_steps": 30, "avatar_size": 1024},
    }


def stored(conn):
    return {row["key"]: row["value"] for row in conn.execute("SELECT key,value FROM site_settings")}


def merge(defaults, override):
    result = dict(defaults)
    for key, value in (override or {}).items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = merge(result[key], value)
        elif key in result:
            result[key] = value
    return result


def effective(conn):
    values = stored(conn)
    result = {section: merge(default, values.get(section)) for section, default in environment_defaults().items()}
    result["smtp"]["password_set"] = "smtp_secret" in values
    return result


def read_section(section):
    from .db import db

    with db() as conn:
        return effective(conn)[section]


def validate(section, value):
    """Return a normalized copy of one settings section or raise ValueError with a readable message."""
    defaults = environment_defaults()[section]
    if not isinstance(value, dict) or set(value) - set(defaults) - {"password_set"}:
        raise ValueError(f"Unknown {section} settings")
    data = merge(defaults, {k: v for k, v in value.items() if k != "password_set"})
    if section == "appearance":
        if data["theme"] not in THEMES:
            raise ValueError("Choose a listed theme")
        # One line each: the name is used in email subjects and sender names, which cannot contain line breaks.
        data["name"] = " ".join(str(data["name"]).split())[:60]
        data["tagline"] = " ".join(str(data["tagline"]).split())[:160]
        if not data["name"]:
            raise ValueError("Enter a site name")
    elif section == "auth":
        if not isinstance(data["password_login"], bool) or not isinstance(data["providers"], dict):
            raise ValueError("Invalid sign-in settings")
        data["providers"] = {name: bool(data["providers"].get(name, True)) for name in ("microsoft", "google")}
    elif section == "smtp":
        data["host"] = str(data["host"]).strip()
        data["username"] = str(data["username"]).strip()[:254]
        data["from_address"] = str(data["from_address"]).strip()[:254]
        data["from_name"] = re.sub(r"[\r\n<>\"]", "", str(data["from_name"])).strip()[:80]
        if data["security"] not in SMTP_SECURITY:
            raise ValueError("Choose STARTTLS, TLS or no encryption")
        try:
            data["port"] = int(data["port"])
        except (TypeError, ValueError) as exc:
            raise ValueError("Enter a port number") from exc
        if not 1 <= data["port"] <= 65535:
            raise ValueError("Enter a port between 1 and 65535")
        if data["host"] and not HOST_PATTERN.fullmatch(data["host"]):
            raise ValueError("Enter a host name without a scheme or path")
        if data["from_address"] and not EMAIL_PATTERN.fullmatch(data["from_address"]):
            raise ValueError("Enter a valid sender address")
        if data["security"] == "none" and data["username"]:
            raise ValueError("Use STARTTLS or TLS when the server needs a password")
        data["enabled"] = bool(data["enabled"])
        if data["enabled"] and not (data["host"] and data["from_address"]):
            raise ValueError("Enter the SMTP host and sender address before enabling email")
    elif section == "email":
        data = {key: bool(data[key]) for key in defaults}
    elif section == "computation":
        data["queue_paused"] = bool(data["queue_paused"])
        data["avatar_steps"] = int(data["avatar_steps"])
        data["avatar_size"] = int(data["avatar_size"])
        if not 12 <= data["avatar_steps"] <= 60:
            raise ValueError("Use between 12 and 60 generation steps")
        if data["avatar_size"] not in (768, 1024):
            raise ValueError("Choose 768 or 1024 pixels")
    return data


def save(conn, section, value, actor_id):
    conn.execute("""INSERT INTO site_settings(key,value,updated_by) VALUES (%s,%s,%s)
                    ON CONFLICT (key) DO UPDATE SET value=excluded.value,updated_by=excluded.updated_by,updated_at=now()""",
                 (section, Jsonb(value), actor_id))


def cipher():
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=b"aiuto-settings-v1",
               info=b"smtp password").derive(os.environ["AIUTO_DB_PASSWORD"].encode())
    return Fernet(base64.urlsafe_b64encode(key))


def save_secret(conn, password, actor_id):
    if password:
        save(conn, "smtp_secret", {"token": cipher().encrypt(password.encode()).decode()}, actor_id)
    else:
        conn.execute("DELETE FROM site_settings WHERE key='smtp_secret'")


def smtp_password(conn):
    row = conn.execute("SELECT value FROM site_settings WHERE key='smtp_secret'").fetchone()
    if not row:
        return ""
    try:
        return cipher().decrypt(row["value"]["token"].encode()).decode()
    except (InvalidToken, KeyError) as exc:
        raise ValueError("The stored SMTP password cannot be read. Enter it again in Settings.") from exc
