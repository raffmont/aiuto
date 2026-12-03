"""Tenant-scoped OpenID Connect sign-in for pre-provisioned accounts."""
import base64
import hashlib
import hmac
import os
import re
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit
from uuid import UUID

import httpx
import jwt
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from .auth import create_session, primary_origin, same_origin, token_hash
from .db import db

router = APIRouter(prefix="/api/sso")
COOKIE = "aiuto_sso"
PROVIDERS = {"microsoft": "Microsoft", "google": "Google Workspace"}


@dataclass(frozen=True)
class Provider:
    name: str
    tenant: str
    client_id: str
    client_secret: str
    issuer: str
    authorize: str
    token: str
    jwks: str


def provider(name):
    if name not in PROVIDERS:
        return None
    prefix = "AIUTO_" + name.upper() + "_"
    client_id = os.getenv(prefix + "CLIENT_ID", "")
    client_secret = os.getenv(prefix + "CLIENT_SECRET", "")
    if not (client_id or client_secret):
        return None
    if not (client_id and client_secret):
        raise ValueError(f"{name} requires a client ID and secret")
    if name == "microsoft":
        tenant = str(UUID(os.getenv(prefix + "TENANT_ID", "")))
        base = f"https://login.microsoftonline.com/{tenant}"
        return Provider(name, tenant, client_id, client_secret, base + "/v2.0",
                        base + "/oauth2/v2.0/authorize", base + "/oauth2/v2.0/token",
                        base + "/discovery/v2.0/keys")
    tenant = os.getenv(prefix + "HOSTED_DOMAIN", "").strip().lower()
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", tenant):
        raise ValueError("Google Workspace requires a hosted domain")
    return Provider(name, tenant, client_id, client_secret, "https://accounts.google.com",
                    "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token",
                    "https://www.googleapis.com/oauth2/v3/certs")


def public_origin():
    origin = primary_origin()
    parsed = urlsplit(origin)
    loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment
            or (parsed.scheme != "https" and not (loopback and parsed.scheme == "http"))):
        raise ValueError("SSO requires an HTTPS origin or an HTTP loopback origin")
    return origin


def enabled_providers():
    """Providers configured in the deployment environment."""
    configured = {name: label for name, label in PROVIDERS.items() if provider(name)}
    if configured:
        public_origin()
    return configured


def active_providers(conn):
    """Configured providers that the administrator has not switched off."""
    from .settings_store import effective

    toggles = effective(conn)["auth"]["providers"]
    return {name: label for name, label in enabled_providers().items() if toggles.get(name, True)}


def redirect_uri(config):
    return public_origin() + "/api/sso/" + config.name + "/callback"


def validated_subject(config, token, keys, nonce):
    header = jwt.get_unverified_header(token)
    candidates = [key for key in keys if key.get("kid") == header.get("kid") and key.get("kty") == "RSA"
                  and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"]
    if not header.get("kid") or len(candidates) != 1:
        raise ValueError("Signing key unavailable")
    issuers = [config.issuer, "accounts.google.com"] if config.name == "google" else [config.issuer]
    claims = jwt.decode(token, jwt.PyJWK.from_dict(candidates[0], algorithm="RS256").key,
                        algorithms=["RS256"], audience=config.client_id, issuer=issuers,
                        options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]}, leeway=30)
    audience = claims["aud"]
    if (("azp" in claims or isinstance(audience, list) and len(audience) > 1)
            and claims.get("azp") != config.client_id):
        raise ValueError("Unexpected authorized party")
    if not isinstance(claims["nonce"], str) or not hmac.compare_digest(claims["nonce"].encode(), nonce.encode()):
        raise ValueError("Unexpected nonce")
    if config.name == "microsoft":
        if claims.get("tid") != config.tenant or claims.get("ver") != "2.0":
            raise ValueError("Unexpected Microsoft tenant")
        return str(UUID(claims["oid"]))
    if claims.get("hd") != config.tenant or not 1 <= len(claims["sub"]) <= 255:
        raise ValueError("Unexpected Google Workspace identity")
    return claims["sub"]


def exchange(config, code, flow):
    with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
        response = client.post(config.token, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(config),
            "client_id": config.client_id, "client_secret": config.client_secret, "code_verifier": flow["verifier"],
        })
        response.raise_for_status()
        token = response.json()["id_token"]
        keys = client.get(config.jwks)
        keys.raise_for_status()
        return validated_subject(config, token, keys.json()["keys"], flow["nonce"])


@router.post("/{name}/start")
def start(name: str, request: Request):
    same_origin(request)
    config = provider(name)
    with db() as conn:
        active = name in active_providers(conn)
    if not config or not active:
        raise HTTPException(404, "Sign-in provider unavailable")
    callback = redirect_uri(config)
    state, nonce, browser, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    fields = {
        "client_id": config.client_id, "redirect_uri": callback, "response_type": "code", "scope": "openid",
        "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256",
    }
    if name == "microsoft":
        fields.update(response_mode="query", scope="openid profile")  # Entra's oid claim requires profile.
    else:
        fields["hd"] = config.tenant
    with db() as conn:
        conn.execute("""INSERT INTO sso_flows(state_hash,browser_hash,provider,nonce,verifier)
                        VALUES (%s,%s,%s,%s,%s)""", (token_hash(state), token_hash(browser), name, nonce, verifier))
    response = RedirectResponse(config.authorize + "?" + urlencode(fields), status_code=303)
    response.set_cookie(COOKIE, browser, max_age=600, path="/api/sso", secure=callback.startswith("https://"),
                        httponly=True, samesite="lax")
    return response


@router.get("/{name}/callback")
def callback(name: str, request: Request, state: str = "", code: str = "", error: str = ""):
    config = provider(name)
    failed = RedirectResponse("/?sso=failed", status_code=303)
    browser = request.cookies.get(COOKIE, "")
    if not config or not browser or not state or len(state) > 128:
        return failed
    with db() as conn:
        if name not in active_providers(conn):
            return failed
    with db() as conn:
        flow = conn.execute("""DELETE FROM sso_flows WHERE state_hash=%s AND browser_hash=%s
                               AND provider=%s AND expires_at>now() RETURNING nonce,verifier""",
                            (token_hash(state), token_hash(browser), name)).fetchone()
    if not flow:
        return failed
    secure = redirect_uri(config).startswith("https://")
    failed.delete_cookie(COOKIE, path="/api/sso", secure=secure, httponly=True, samesite="lax")
    if not code or error or len(code) > 4096:
        return failed
    try:
        subject = exchange(config, code, flow)
    except (httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError, TypeError, AttributeError):
        return failed
    with db() as conn:
        actor = conn.execute("""SELECT a.id,a.username,a.role FROM sso_identities i JOIN accounts a ON i.actor=a.id
                                WHERE i.provider=%s AND i.tenant=%s AND i.subject=%s AND NOT a.disabled
                                FOR UPDATE OF a""", (name, config.tenant, subject)).fetchone()
        if not actor or not conn.execute("""SELECT 1 FROM sso_identities
            WHERE provider=%s AND tenant=%s AND subject=%s AND actor=%s""",
            (name, config.tenant, subject, actor["id"])).fetchone():
            return failed
        # The intermediate same-site page loads before /api/me checks the Strict session cookie.
        response = RedirectResponse("/", status_code=303)
        response.delete_cookie(COOKIE, path="/api/sso", secure=secure, httponly=True, samesite="lax")
        create_session(conn, request, response, actor)
        return response
