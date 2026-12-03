import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from .db import db
from .ingestion import UPLOAD_MIB
from .privacy import AUDIT_DAYS, PRACTICE_DAYS, TRANSCRIPT_DAYS
from .settings_store import THEMES, effective
from .sso import active_providers, enabled_providers

router = APIRouter(prefix="/api")
LOGOS = {"logo.png": "image/png", "logo.webp": "image/webp", "logo.jpg": "image/jpeg"}
BRANDING_DIR = Path("/branding")


def logo_file():
    for name, media_type in LOGOS.items():
        path = BRANDING_DIR / name
        if not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= 1024 * 1024:
            return path, media_type
    return None


def stored_logo(conn):
    return conn.execute("SELECT media_type,data,updated_at FROM site_assets WHERE name='logo'").fetchone()


def public_link(key):
    value = os.getenv(key, "").strip()
    if not value:
        return None
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError(f"{key} must be a public HTTPS URL")
    return value


def validate_environment():
    """Fail at start-up on an invalid deployment configuration. Stored settings are validated when saved."""
    if os.getenv("AIUTO_THEME", "parthenope") not in THEMES:
        raise ValueError(f"Unknown AIUTO_THEME: {os.getenv('AIUTO_THEME')}")
    enabled_providers()
    public_link("AIUTO_PRIVACY_NOTICE_URL")
    public_link("AIUTO_ACCESSIBILITY_STATEMENT_URL")


def settings(conn):
    values = effective(conn)
    appearance, auth = values["appearance"], values["auth"]
    providers = active_providers(conn)
    logo = stored_logo(conn)
    version = int(logo["updated_at"].timestamp()) if logo else 0
    return {
        "name": appearance["name"],
        "tagline": appearance["tagline"],
        "theme": appearance["theme"],
        "logo": f"/api/branding/logo?v={version}" if logo or logo_file() else None,
        "providers": providers,
        "password_login": auth["password_login"] or not providers,
        "password_reset": bool(values["smtp"]["enabled"] and values["email"]["password_reset"] and auth["password_login"]),
        "controller": os.getenv("AIUTO_PRIVACY_CONTROLLER", "").strip()[:160],
        "contact": os.getenv("AIUTO_PRIVACY_CONTACT", "").strip()[:200],
        "privacy_notice": public_link("AIUTO_PRIVACY_NOTICE_URL"),
        "accessibility_statement": public_link("AIUTO_ACCESSIBILITY_STATEMENT_URL"),
        "upload_mib": UPLOAD_MIB,
        "transcript_days": TRANSCRIPT_DAYS,
        "practice_days": PRACTICE_DAYS,
        "audit_days": AUDIT_DAYS,
    }


@router.get("/site")
def site_settings():
    with db() as conn:
        return settings(conn)


@router.get("/branding/logo")
def brand_logo():
    with db() as conn:
        logo = stored_logo(conn)
    if logo:
        return Response(bytes(logo["data"]), media_type=logo["media_type"],
                        headers={"Cache-Control": "public, max-age=300"})
    logo = logo_file()
    if not logo:
        raise HTTPException(404, "Logo unavailable")
    path, media_type = logo
    return FileResponse(path, media_type=media_type)
