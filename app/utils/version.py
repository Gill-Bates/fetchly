#!/usr/bin/env python3
#
# app/utils/version.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Version and build information for fetchly."""

from __future__ import annotations

import logging
import os
import re
import subprocess
from functools import lru_cache
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING

from gillbates_github_release_checker import project_version

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).absolute().parent.parent.parent
_DIST_NAME = "fetchly"  # pyproject distribution name, for the installed fallback


def _read_file(name: str) -> str | None:
    """Read *name* from the project root. Return None if missing or unreadable."""
    try:
        return (_PROJECT_ROOT / name).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as e:
        logger.debug("Unable to read %s from %s: %s", name, _PROJECT_ROOT, e)
        return None


@lru_cache(maxsize=1)
def get_version() -> str:
    """Application version from pyproject.toml (the single source of truth: the
    release workflow checks the git tag against it, and the image bundles it),
    then installed distribution metadata, then 'dev'.
    """
    return project_version(_PROJECT_ROOT / "pyproject.toml", distribution=_DIST_NAME) or "dev"


@lru_cache(maxsize=1)
def get_build_info() -> str:
    """Return build info from the BUILD_INFO file, or 'dev'."""
    return _read_file("BUILD_INFO") or "dev"


_FFMPEG_VERSION_RE = re.compile(r"ffmpeg version (\S+)")
_DENO_VERSION_RE = re.compile(r"deno (\S+)")
_LIBRESPEED_VERSION_RE = re.compile(r"^librespeed-cli v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)(?:\s|$)")


def _tool_version(cmd: list[str], *, label: str, timeout: float, pattern: re.Pattern[str] | None) -> str:
    """Run a ``--version`` style command; return the version or 'unavailable'.

    Without ``pattern`` the stripped stdout is the version; with it, the first
    capture group searched in the first stdout line.
    """
    try:
        result = subprocess.run(
            cmd,
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        logger.warning("Unable to read %s version: %s", label, exc)
        return "unavailable"

    stdout = result.stdout or ""
    if pattern is None:
        return stdout.strip() or "unavailable"
    first_line = stdout.splitlines()[0] if stdout else ""
    match = pattern.search(first_line)
    return match.group(1) if match else "unavailable"


# Tool versions. Each shells out and blocks (up to its timeout) on the first
# call; lru_cache makes later calls free. Async callers use asyncio.to_thread().
@lru_cache(maxsize=1)
def get_ytdlp_version() -> str:
    """Installed yt-dlp version, or 'unavailable'."""
    return _tool_version(["yt-dlp", "--version"], label="yt-dlp", timeout=3, pattern=None)


@lru_cache(maxsize=1)
def get_ffmpeg_version() -> str:
    """Installed ffmpeg version, or 'unavailable'."""
    return _tool_version(["ffmpeg", "-version"], label="ffmpeg", timeout=3, pattern=_FFMPEG_VERSION_RE)


@lru_cache(maxsize=1)
def get_librespeed_version() -> str:
    """Installed LibreSpeed CLI version, or 'unavailable'."""
    return _tool_version(
        ["librespeed-cli", "--version"], label="librespeed-cli", timeout=3, pattern=_LIBRESPEED_VERSION_RE
    )


@lru_cache(maxsize=1)
def get_ytdlp_ejs_version() -> str:
    """Installed yt-dlp-ejs version, or 'unavailable' (needed for full YouTube
    support, alongside a JS runtime).
    """
    try:
        return metadata.version("yt-dlp-ejs")
    except metadata.PackageNotFoundError:
        logger.warning("yt-dlp-ejs is not installed; YouTube support may be degraded")
        return "unavailable"


@lru_cache(maxsize=1)
def get_js_runtime_version() -> str:
    """deno version yt-dlp-ejs runs on, or 'unavailable' (deno is the only JS
    runtime yt-dlp enables by default; just needs to be on PATH).
    """
    return _tool_version(["deno", "--version"], label="deno", timeout=5, pattern=_DENO_VERSION_RE)


_WAVESURFER_VERSION_RE = re.compile(r"^\d+(?:\.\d+)*(?:[-+][0-9A-Za-z.-]+)?$")


@lru_cache(maxsize=1)
def get_wavesurfer_version() -> str:
    """WaveSurfer.js version: ENV WAVESURFER_VERSION (exported by the container
    entrypoint), else the file the image build wrote, else 'unavailable'.

    The file fallback covers every start that bypasses the entrypoint
    (``docker exec``, a custom command); the vendored bundle has no marker of
    its own.
    """
    env_value = (os.environ.get("WAVESURFER_VERSION") or "").strip()
    if env_value:
        return env_value
    # The image build writes the version it fetched to /app/.wavesurfer_version.
    value = _read_file(".wavesurfer_version")
    if value and _WAVESURFER_VERSION_RE.fullmatch(value):
        return value
    return "unavailable"


# VERSION and BUILD_INFO are lazy: I/O is deferred to first attribute access.
def __getattr__(name: str) -> str:
    if name == "VERSION":
        return get_version()
    if name == "BUILD_INFO":
        return get_build_info()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), "VERSION", "BUILD_INFO"})


if TYPE_CHECKING:  # so version.VERSION is typed as str
    VERSION: str
    BUILD_INFO: str
