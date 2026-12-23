#!/usr/bin/env python3
#
# app/routes/auth.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Authentication routes and helpers."""

from __future__ import annotations

import asyncio
import hmac
import logging
from hashlib import pbkdf2_hmac, sha256
from typing import TYPE_CHECKING, Final

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from gillbates_auth_toolkit import (
    HONEYPOT_FIELD_NAME,
    PROOF_FIELD_NAME,
    HoneypotOutcome,
    issue_honeypot_challenge,
    verify_honeypot,
)
from pydantic import BaseModel, ConfigDict, Field

from ..auth.rate_limit import rate_limit
from ..auth.session import (
    SESSION_COOKIE,
    create_session,
    delete_session_cookie,
    get_cached_authentication_enabled,
    invalidate_current_session,
    set_session_cookie,
    validate_session,
)
from ..utils.db import get_settings

if TYPE_CHECKING:
    from fastapi.templating import Jinja2Templates

logger = logging.getLogger(__name__)

router = APIRouter()

# One generic message for every honeypot failure (filled, bad/expired
# token, too-fast submit) so a caller cannot tell which check tripped.
_HONEYPOT_REJECTED_MESSAGE = "We couldn't verify your submission. Please reload the page and try again."

# Stand-in principal while authentication is off - the auth dependencies just
# need some stable truthy value. Never a login name (the real one comes from
# the admin_username setting when authentication is on).
LOCAL_USER: Final = "local"

_HONEYPOT_PURPOSE: Final = "login"

_templates: Jinja2Templates | None = None
_SECRET_KEY: str = ""


def get_csrf_token(request: Request) -> str:
    """Read the CSRF token CSRFMiddleware attached to request.state.

    Empty when the request path is not one of the middleware's protected
    paths (see middleware/csrf.py), which never happens for a page that
    renders a form needing this token.
    """
    return getattr(request.state, "csrf_token", "")


def _login_template_context(request: Request, **extra: object) -> dict[str, object]:
    context: dict[str, object] = {"csrf_token": get_csrf_token(request)}
    context.update(extra)
    return context


def init_auth(templates: Jinja2Templates, secret_key: str) -> None:
    """Initialize the auth module. No bootstrap credential: the admin account
    is created in Settings → Security and lives only in the database.
    """
    global _templates, _SECRET_KEY
    _templates = templates
    _SECRET_KEY = secret_key


def _derive_salt(username: str) -> bytes:
    return sha256(f"{_SECRET_KEY}:{username}:salt".encode()).digest()


def _derive_pepper() -> str:
    return sha256(f"{_SECRET_KEY}:pepper".encode()).hexdigest()


def hash_password(username: str, password: str) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256."""
    peppered = f"{password}:{_derive_pepper()}".encode()
    return pbkdf2_hmac("sha256", peppered, _derive_salt(username), 200_000).hex()


def has_admin_credentials(settings: dict[str, object] | None = None) -> bool:
    """Return whether a username *and* password hash are stored.

    Authentication cannot be switched on without both; the settings API refuses
    the flag otherwise, so an enabled-but-credential-less state should never be
    reachable.
    """
    if settings is None:
        try:
            settings = get_settings(include_internal=True)
        except Exception:
            logger.exception("Unable to load admin credentials")
            return False
    username = str(settings.get("admin_username") or "").strip()
    password_hash = str(settings.get("admin_password_hash") or "").strip()
    return bool(username and password_hash)


def verify_login(username: str, password: str) -> bool:
    """Verify login credentials against the stored admin account."""
    return verify_login_version(username, password) is not None


def verify_login_version(username: str, password: str) -> int | None:
    """Verify credentials; return the session_version of the verified snapshot.

    ``None`` means the login failed. The version belongs to the same settings
    read the credentials were checked against, so a token signed with it dies
    if the password changes before the token is issued.
    """
    try:
        settings = get_settings(include_internal=True)
    except Exception:
        # A storage failure must never authenticate anyone: there is no
        # fallback credential to fall back to.
        logger.exception("Unable to load authentication settings")
        return None

    stored_user = str(settings.get("admin_username") or "").strip()
    stored_hash = str(settings.get("admin_password_hash") or "").strip()
    if not stored_user or not stored_hash:
        # Authentication is on but no account exists - an inconsistent state
        # the settings API prevents. Fail closed; recovering means clearing
        # enable_authentication in the settings table.
        logger.error("Authentication is enabled but no admin account is stored; login is impossible")
        return None

    # The salt is derived from the username, so the candidate hash has to be
    # computed against the *stored* name, not the submitted one.
    password_ok = hmac.compare_digest(hash_password(stored_user, password), stored_hash)
    # Compared as bytes: compare_digest() rejects str operands containing
    # non-ASCII, so a submitted username like "bäcker" would raise TypeError
    # and surface as a 500 instead of a plain failed login.
    username_ok = hmac.compare_digest(username.encode("utf-8"), stored_user.encode("utf-8"))
    if not (username_ok and password_ok):
        return None
    try:
        return max(0, int(settings.get("session_version", 0) or 0))
    except TypeError, ValueError:
        return None


def current_user(request: Request) -> str | None:
    """Current user from the session cookie, or LOCAL_USER when auth is off."""
    if not is_authentication_enabled():
        return LOCAL_USER
    return validate_session(request.cookies.get(SESSION_COOKIE))


def is_authentication_enabled() -> bool:
    """Return whether the application requires a login.

    Reads the in-memory session-settings cache, not sqlite: ``current_user()``
    calls this inline on every HTML page and SSE tick, so a blocking read would
    hit the event loop. The cache fails closed and is refreshed at startup, on
    every settings write, and periodically (see refresh_session_settings_cache).
    """
    return get_cached_authentication_enabled()


def require_user(request: Request) -> str:
    """Dependency: authenticated user, else 401."""
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def require_user_json(request: Request) -> str:
    """Dependency: authenticated user, else 401 with a JSON-friendly detail."""
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="unauthorized")
    return user


def require_html_auth(request: Request) -> RedirectResponse | None:
    """Return a /login redirect when not authenticated, else None."""
    if current_user(request):
        return None
    return RedirectResponse(url="/login", status_code=303)


def _require_templates() -> Jinja2Templates:
    if _templates is None:
        raise RuntimeError("Auth module not initialized. Call init_auth() before using routes.")
    return _templates


async def _do_logout(request: Request) -> RedirectResponse:
    """Clear the cookie and revoke every outstanding session.

    Tokens are stateless HMAC signatures, so there is no per-token row to
    delete; bumping session_version is what makes a copied cookie useless
    after logout, not just the cookie deletion on this response.
    """
    # Only meaningful with a real, currently-valid session to revoke.
    # validate_session() checks the signature, expiry and session version -
    # a merely-present cookie is not enough: session_version is bumped
    # globally (fetchly is single-admin), so accepting any cookie value here
    # would let an unauthenticated visitor force-logout the real admin by
    # POSTing /logout with a garbage or expired fetchly_session cookie. CSRF
    # protection alone does not stop this - it only blocks other origins,
    # not a visitor calling the endpoint directly with their own valid
    # CSRF pair.
    if is_authentication_enabled():
        username = validate_session(request.cookies.get(SESSION_COOKIE))
        if username:
            await asyncio.to_thread(invalidate_current_session, username)
    response = RedirectResponse(url="/login", status_code=303)
    delete_session_cookie(response, request)
    return response


@router.get("/login", response_class=HTMLResponse, dependencies=[Depends(rate_limit("20/minute"))])
async def login_page(request: Request):
    if current_user(request):
        return RedirectResponse(url="/", status_code=303)

    templates = _require_templates()
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context=_login_template_context(
            request,
            honeypot=issue_honeypot_challenge(_SECRET_KEY.encode(), _HONEYPOT_PURPOSE),
        ),
    )


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)
    contact_reference: str = Field(default="", max_length=1024)
    form_proof: str = Field(default="", max_length=1024)


@router.post("/login", dependencies=[Depends(rate_limit("5/minute"))])
async def login(request: Request, body: LoginRequest):
    if not is_authentication_enabled():
        # No login gate: skip honeypot/credential checks; current_user() grants
        # LOCAL_USER anyway.
        return JSONResponse(content={"ok": True, "redirect": "/"})

    outcome = verify_honeypot(
        _SECRET_KEY.encode(),
        _HONEYPOT_PURPOSE,
        token=getattr(body, PROOF_FIELD_NAME),
        honeypot=getattr(body, HONEYPOT_FIELD_NAME),
    )
    if outcome is not HoneypotOutcome.OK:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "detail": _HONEYPOT_REJECTED_MESSAGE},
        )

    verified_version = await asyncio.to_thread(verify_login_version, body.username, body.password)
    if verified_version is None:
        return JSONResponse(
            status_code=401,
            content={"ok": False, "detail": "Invalid credentials"},
        )

    token = create_session(body.username, session_version=verified_version)
    response = JSONResponse(content={"ok": True, "redirect": "/"})
    try:
        set_session_cookie(response, token, request)
    except ValueError:
        # The version moved on after verification (password change, logout,
        # auth toggle): the credentials checked are no longer current.
        return JSONResponse(
            status_code=401,
            content={"ok": False, "detail": "Invalid credentials"},
        )
    return response


@router.post("/logout", dependencies=[Depends(rate_limit("20/minute"))])
async def logout_post(request: Request):
    return await _do_logout(request)
