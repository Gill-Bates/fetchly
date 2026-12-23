#!/usr/bin/env python3
#
# run.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import logging
import os
import re
from pathlib import Path

import uvicorn

from app.auth.rate_limit import validate_trusted_proxy_hosts
from app.runtime.gunicorn_logging import LOG
from app.utils.banner import print_banner_once
from app.utils.boolean import parse_bool_text
from app.utils.fs import get_data_dir

_VALID_LOG_LEVELS = frozenset(logging.getLevelNamesMapping())


class RedactingFormatter(logging.Formatter):
    """Wraps the line formatter and redacts sensitive data from the final line."""

    SENSITIVE_PATTERNS = (
        (
            re.compile(
                r"(?P<key>\b(?:auth_token|fetchly_csrf|fetchly_session|session|token)\b=)(?P<value>[^&;\s]+)",
                re.IGNORECASE,
            ),
            r"\g<key>***REDACTED***",
        ),
        (
            re.compile(r"(authorization:\s*)(bearer\s+)?([^\s]+)", re.IGNORECASE),
            r"\1\2***REDACTED***",
        ),
        (re.compile(r"(x-api-key:\s*)([^\s]+)", re.IGNORECASE), r"\1***REDACTED***"),
    )

    def __init__(self, inner: logging.Formatter) -> None:
        super().__init__()
        self._inner = inner

    def format(self, record: logging.LogRecord) -> str:
        message = self._inner.format(record)
        for pattern, replacement in self.SENSITIVE_PATTERNS:
            message = pattern.sub(replacement, message)
        return message


def _env_truthy(value: str | None) -> bool:
    return parse_bool_text(value or "") is True


def _env_str(name: str, default: str) -> str:
    raw = os.environ.get(name, default)
    values = [part.strip() for part in raw.split(",") if part.strip()]
    return ",".join(values) if values else default


def _env_paths(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name)
    if raw is None:
        return default
    values = [part.strip() for part in raw.split(",") if part.strip()]
    return values or default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid integer for {name}: {raw!r}") from exc


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"Invalid float for {name}: {raw!r}") from exc


def _env_log_level(name: str, default: str = "INFO") -> str:
    value = os.environ.get(name, default).strip().upper()
    if value not in _VALID_LOG_LEVELS:
        raise ValueError(f"Invalid {name}: {value!r} (valid: {', '.join(sorted(_VALID_LOG_LEVELS))})")
    return value


def _configure_logging(log_level: str) -> None:
    LOG.setup(log_level)
    for handler in logging.getLogger().handlers:
        handler.setFormatter(RedactingFormatter(LOG.formatter()))


def main() -> None:
    print_banner_once()

    log_level = _env_log_level("LOG_LEVEL", "INFO")
    _configure_logging(log_level)
    reload_enabled = _env_truthy(os.environ.get("UVICORN_RELOAD"))
    reload_excludes = None
    reload_dirs = None
    if reload_enabled:
        app_root = Path(__file__).resolve().parent
        reload_excludes = _env_paths(
            "UVICORN_RELOAD_EXCLUDES",
            [str(get_data_dir()), str(app_root / ".git")],
        )
        # watchfiles watches cwd when reload_dirs is unset, and reload_excludes
        # cannot carve data/ back out of a top-level watch. Watching only the
        # source dirs keeps data/ and .git/ off the raw watcher (which is what
        # actually silences the DEBUG noise from every job DB write).
        reload_dirs = _env_paths(
            "UVICORN_RELOAD_DIRS",
            [str(app_root / "app"), str(app_root / "middleware")],
        )
    host = os.environ.get("HOST", "127.0.0.1")
    port = _env_int("PORT", 8000)
    graceful_shutdown_timeout = _env_float("UVICORN_TIMEOUT_GRACEFUL_SHUTDOWN", 10.0)
    forwarded_allow_ips = _env_str(
        "FORWARDED_ALLOW_IPS",
        "127.0.0.1,::1",
    )
    forwarded_allow_ips = validate_trusted_proxy_hosts(forwarded_allow_ips)

    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=reload_enabled,
        reload_dirs=reload_dirs,
        reload_excludes=reload_excludes,
        # The app installs its own validated proxy-header middleware; Uvicorn's
        # stays off so the real socket peer survives for the rate-limit check.
        proxy_headers=False,
        forwarded_allow_ips=forwarded_allow_ips,
        timeout_graceful_shutdown=graceful_shutdown_timeout,
        log_config=None,
        log_level=logging.getLevelNamesMapping()[log_level],
    )


if __name__ == "__main__":
    main()
elif __name__ == "__mp_main__":
    # The reload server runs in a spawned child that re-imports this file but not main().
    _configure_logging(_env_log_level("LOG_LEVEL", "INFO"))
