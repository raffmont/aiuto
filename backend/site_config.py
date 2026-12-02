import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .auth import password_login_enabled
from .ingestion import UPLOAD_MIB
from .privacy import AUDIT_DAYS, PRACTICE_DAYS, TRANSCRIPT_DAYS
from .sso import enabled_providers

router = APIRouter(prefix="/api")
THEMES = {"parthenope", "classic", "high-contrast"}
LOGOS = {"logo.png": "image/png", "logo.webp": "image/webp", "logo.jpg": "image/jpeg"}
BRANDING_DIR = Path("/branding")


def logo_file():
    for name, media_type in LOGOS.items():
        path = BRANDING_DIR / name
        if not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= 1024 * 1024:
            return path, media_type
    return None


def public_link(key):
    value = os.getenv(key, "").strip()
    if not value:
        return None
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError(f"{key} must be a public HTTPS URL")
    return value


def settings():
    theme = os.getenv("AIUTO_THEME", "parthenope")
    if theme not in THEMES:
        raise ValueError(f"Unknown AIUTO_THEME: {theme}")
    providers = enabled_providers()
    if not providers and not password_login_enabled():
        raise ValueError("Configure at least one sign-in method")
    return {
        "name": os.getenv("AIUTO_BRAND_NAME", "AIuto").strip()[:60] or "AIuto",
        "tagline": os.getenv("AIUTO_TAGLINE", "Practice for your next assessment.").strip()[:160],
        "theme": theme,
        "logo": "/api/branding/logo" if logo_file() else None,
        "providers": providers,
        "password_login": password_login_enabled(),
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
    return settings()


@router.get("/branding/logo")
def brand_logo():
    logo = logo_file()
    if not logo:
        raise HTTPException(404, "Logo unavailable")
    path, media_type = logo
    return FileResponse(path, media_type=media_type)
