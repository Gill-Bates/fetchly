#!/usr/bin/env python3
#
# middleware/csrf.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""CSRF middleware and helpers for fetchly login/session routes."""

from __future__ import annotations

import re
import secrets
from collections.abc import Awaitable, Callable
from typing import Final
from urllib.parse import parse_qs, urlparse

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp

from app.auth.session import resolve_cookie_secure

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# Sec-Fetch-Site values that indicate the request came from this app's own
# origin, or from a context with no meaningful site at all (typed URL,
# bookmark). "same-site" is deliberately excluded: a sibling subdomain that
# can toss a same-site cookie is exactly the gap the double-submit check
# alone does not close.
_SAME_ORIGIN_FETCH_SITES = frozenset({"same-origin", "none"})

# Characters that must not appear in a cookie name per RFC 6265.
_BAD_COOKIE_NAME_CHARS = re.compile(r"[;=\s]")

_DEFAULT_PORTS: Final[dict[str, int]] = {"http": 80, "https": 443}
_MAX_CSRF_FORM_BODY_BYTES: Final[int] = 64 * 1024


class _FormBodyTooLargeError(Exception):
    """The form token cannot be read within the CSRF body budget."""


def _effective_port(scheme: str, port: int | None) -> int | None:
    """Normalize an explicit default port to None, matching browser Origin/Referer.

    A proxy that forwards ``Host: example.com:443`` makes request.url.port
    read 443, while a compliant browser's own Origin header omits the default
    port entirely (RFC 6454). Comparing the raw values would flag every such
    same-origin request as cross-site.
    """
    default = _DEFAULT_PORTS.get(scheme.lower())
    return None if port == default else port


def generate_csrf_token() -> str:
    """Return a random token suitable for double-submit cookie CSRF protection."""
    return secrets.token_urlsafe(32)


class CSRFMiddleware:
    """Double-submit cookie CSRF middleware for selected state-changing routes."""

    # No Max-Age: a fixed one shorter than session_max_days would expire the CSRF
    # cookie in a long-open tab while the login is still valid, so writes would 403.
    _COOKIE_SAMESITE = "lax"
    _COOKIE_PATH = "/"

    def __init__(
        self,
        app: ASGIApp,
        *,
        csrf_cookie_name: str,
        protected_paths: tuple[str, ...],
    ) -> None:
        self.app = app
        self._csrf_cookie_name = csrf_cookie_name
        self._protected_paths = protected_paths

        if _BAD_COOKIE_NAME_CHARS.search(csrf_cookie_name):
            raise ValueError("csrf_cookie_name contains illegal characters")

        # Required, not defaulted: a default would drift out of sync with the
        # real prefix list in app/main.py.
        if not protected_paths:
            raise ValueError("protected_paths must not be empty")

        for p in protected_paths:
            if not p.startswith("/"):
                raise ValueError(f"protected_paths must start with '/': {p}")

    def _path_protected(self, path: str) -> bool:
        return any(path == p or path.startswith(p + "/") for p in self._protected_paths)

    @staticmethod
    def _is_cross_site(request: Request) -> bool:
        """Return True when Sec-Fetch-Site or Origin/Referer show this request
        did not originate from the app's own origin.

        This is additive to the double-submit token check, not a replacement:
        a same-site subdomain that can set a matching CSRF cookie value would
        still pass the token comparison, so the token alone does not stop it.
        Absence of every signal is treated as unknown, not as a pass - but the
        double-submit token check downstream still has to succeed either way.
        """
        fetch_site = request.headers.get("sec-fetch-site")
        if fetch_site is not None:
            return fetch_site.strip().lower() not in _SAME_ORIGIN_FETCH_SITES

        request_host = (request.url.hostname or "").lower()
        request_port = _effective_port(request.url.scheme, request.url.port)
        for header_name in ("origin", "referer"):
            value = request.headers.get(header_name)
            if not value:
                continue
            try:
                parsed = urlparse(value)
                origin_port = _effective_port(parsed.scheme, parsed.port)
            except ValueError:
                return True
            if not parsed.hostname:
                # e.g. "Origin: null" from a sandboxed/redirected context -
                # not distinguishable from same-origin, but not verifiable
                # either, so it cannot be trusted as a pass.
                return True
            return parsed.hostname.lower() != request_host or origin_port != request_port

        return False

    @staticmethod
    def _normalize_content_type(content_type: str) -> str:
        return content_type.split(";", 1)[0].strip().lower()

    @staticmethod
    def _build_replay_receive(body: bytes) -> Callable[[], Awaitable[dict]]:
        body_sent = False

        async def receive_with_body() -> dict:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.request", "body": b"", "more_body": False}

        return receive_with_body

    @staticmethod
    async def _read_body(receive: Callable[[], Awaitable[dict]]) -> tuple[bytes, bool]:
        """Read a bounded form body, returning ``(body, disconnected)``.

        A truncated (``disconnected``) body must not be parsed or replayed - it
        can carry a valid ``csrf_token`` while the other fields are missing.
        """
        chunks: list[bytes] = []
        size = 0

        while True:
            message = await receive()
            message_type = message.get("type")

            if message_type == "http.disconnect":
                return b"".join(chunks), True
            if message_type != "http.request":
                continue

            chunk = message.get("body", b"")
            if chunk:
                size += len(chunk)
                if size > _MAX_CSRF_FORM_BODY_BYTES:
                    raise _FormBodyTooLargeError
                chunks.append(chunk)
            if not message.get("more_body", False):
                break

        return b"".join(chunks), False

    async def _extract_form_token(
        self,
        scope: dict,
        receive: Callable[[], Awaitable[dict]],
        content_type: str,
    ) -> tuple[str | None, bytes, bool]:
        body, disconnected = await self._read_body(receive)
        if disconnected:
            return None, body, True

        if content_type == "application/x-www-form-urlencoded":
            try:
                form_data = parse_qs(body.decode("utf-8"), keep_blank_values=True)
            except UnicodeDecodeError:
                return None, body, False
            return form_data.get("csrf_token", [None])[0], body, False

        if content_type == "multipart/form-data":
            request = Request(scope, receive=self._build_replay_receive(body))
            try:
                form_data = await request.form()
            except ValueError:
                return None, body, False
            return form_data.get("csrf_token"), body, False

        return None, body, False

    async def _reject(
        self,
        detail: str,
        *,
        scope: dict,
        receive: Callable[[], Awaitable[dict]],
        send: Callable[[dict], Awaitable[None]],
        set_cookie_value: str | None = None,
        secure: bool = False,
        status_code: int = 403,
    ) -> None:
        """Return a rejection JSON response, optionally setting the CSRF cookie."""
        response = JSONResponse(status_code=status_code, content={"detail": detail})
        if set_cookie_value is not None:
            response.set_cookie(
                key=self._csrf_cookie_name,
                value=set_cookie_value,
                path=self._COOKIE_PATH,
                httponly=False,
                secure=secure,
                samesite=self._COOKIE_SAMESITE,  # type: ignore[arg-type]
            )
        await response(scope, receive, send)

    def _cookie_header(self, value: str, *, secure: bool) -> str:
        """Serialize the CSRF cookie for direct header injection."""
        parts = [
            f"{self._csrf_cookie_name}={value}",
            f"Path={self._COOKIE_PATH}",
            f"SameSite={self._COOKIE_SAMESITE.capitalize()}",
        ]
        if secure:
            parts.append("Secure")
        # Intentionally omit HttpOnly so JavaScript can read the token.
        return "; ".join(parts)

    async def __call__(
        self,
        scope: dict,
        receive: Callable[[], Awaitable[dict]],
        send: Callable[[dict], Awaitable[None]],
    ) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        csrf_cookie = request.cookies.get(self._csrf_cookie_name)
        is_new_cookie = False

        if not csrf_cookie:
            csrf_cookie = generate_csrf_token()
            is_new_cookie = True

        # Expose the current token to downstream handlers (e.g., for HTML meta tags).
        scope.setdefault("state", {})["csrf_token"] = csrf_cookie

        method = request.method
        path = request.url.path
        secure = resolve_cookie_secure(request)

        # A consumed body must be replayed for downstream handlers.
        body_cache: bytes | None = None
        body_consumed = False

        if method not in SAFE_METHODS and self._path_protected(path):
            if self._is_cross_site(request):
                await self._reject(
                    "Cross-origin request rejected",
                    scope=scope,
                    receive=receive,
                    send=send,
                    set_cookie_value=csrf_cookie if is_new_cookie else None,
                    secure=secure,
                )
                return

            sent_token = request.headers.get("X-CSRF-Token")  # JS fetch path
            if not sent_token:  # traditional form submit
                content_type = self._normalize_content_type(request.headers.get("content-type", ""))
                if content_type in {
                    "application/x-www-form-urlencoded",
                    "multipart/form-data",
                }:
                    content_length = request.headers.get("content-length")
                    if (
                        content_length
                        and content_length.isdecimal()
                        and int(content_length) > _MAX_CSRF_FORM_BODY_BYTES
                    ):
                        await self._reject(
                            "CSRF form body too large",
                            scope=scope,
                            receive=receive,
                            send=send,
                            secure=secure,
                            status_code=413,
                        )
                        return
                    try:
                        sent_token, body_cache, disconnected = await self._extract_form_token(
                            scope, receive, content_type
                        )
                    except _FormBodyTooLargeError:
                        await self._reject(
                            "CSRF form body too large",
                            scope=scope,
                            receive=receive,
                            send=send,
                            secure=secure,
                            status_code=413,
                        )
                        return
                    body_consumed = True
                    if disconnected:
                        # Body is truncated; neither validating the token nor
                        # replaying it downstream would be meaningful.
                        await self._reject(
                            "Incomplete request body",
                            scope=scope,
                            receive=receive,
                            send=send,
                            secure=secure,
                            status_code=400,
                        )
                        return

            if not sent_token:
                await self._reject(
                    "Missing CSRF token",
                    scope=scope,
                    receive=receive,
                    send=send,
                    set_cookie_value=csrf_cookie if is_new_cookie else None,
                    secure=secure,
                )
                return

            # Bytes, because compare_digest() raises TypeError on non-ASCII str; a
            # multipart file part named csrf_token is not a str and never matches.
            if not isinstance(sent_token, str) or not secrets.compare_digest(
                csrf_cookie.encode("utf-8", "surrogateescape"), sent_token.encode("utf-8", "surrogateescape")
            ):
                await self._reject(
                    "Invalid CSRF token",
                    scope=scope,
                    receive=receive,
                    send=send,
                    set_cookie_value=csrf_cookie if is_new_cookie else None,
                    secure=secure,
                )
                return

        if body_consumed and body_cache is not None:
            receive = self._build_replay_receive(body_cache)

        async def send_wrapper(message: dict) -> None:
            if is_new_cookie and message.get("type") == "http.response.start":
                status = message.get("status", 200)
                if status not in (204, 304, 205):
                    headers = MutableHeaders(scope=message)
                    headers.append(
                        "set-cookie",
                        self._cookie_header(csrf_cookie, secure=secure),
                    )
            await send(message)

        await self.app(scope, receive, send_wrapper)
