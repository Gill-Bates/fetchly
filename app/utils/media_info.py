#!/usr/bin/env python3
#
# app/utils/media_info.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Platform-neutral yt-dlp metadata lookup."""

import asyncio
import json
import logging
import math
import selectors
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from time import monotonic
from typing import Any, Final, TypedDict
from urllib.parse import urlsplit, urlunsplit

from .cookie_args import cookie_args_for_url
from .duration import format_clock
from .platform import detect_platform, validate_media_url
from .youtube import normalize_info_url
from .ytdlp import FILTERED_EXIT_CODE, LivestreamError, is_upcoming_error, source_args

logger = logging.getLogger(__name__)

_CACHE_TTL_SECONDS = 300
_INFO_CACHE_MAXSIZE = 256
_YOUTUBE_FALLBACK_PLAYER_CLIENT = "android"
_SUBPROCESS_TIMEOUT_SECONDS = 20
# --dump-single-json on a playlist page can run to tens of MiB. Nothing this
# module reads out of the payload needs that much, and json.loads() on it is
# what actually hurts, so anything past the cap is dropped before parsing.
_MAX_INFO_JSON_BYTES = 16 * 1024 * 1024
_MAX_INFO_STDERR_BYTES = 64 * 1024
# Cap in-flight extractions. Extraction shells out to yt-dlp rather than
# calling it in-process because a hung in-process call cannot be killed - it
# would hold a slot in the shared asyncio thread pool forever; a subprocess
# can be killed on timeout.
#
# Metadata lookups get their own bounded thread pool rather than the asyncio
# default executor. A caller's asyncio.wait_for() (see app/routes/api.py)
# only cancels the *awaiting* coroutine - the yt-dlp call already submitted to
# a thread keeps running to completion regardless, and YouTube can retry with
# a second player client sequentially inside that same call (up to ~2 *
# _SUBPROCESS_TIMEOUT_SECONDS). On the shared default executor that thread
# would stay occupied - starving unrelated asyncio.to_thread() work (DB
# calls, other routes) app-wide. A dedicated pool isolates the damage to
# metadata lookups, and its worker count is what actually bounds concurrency:
# a lookup beyond the pool size simply waits for a free thread, unlike a semaphore whose
# release is tied to the caller giving up rather than the thread finishing.
_METADATA_MAX_WORKERS: Final = 4
_METADATA_EXECUTOR: Final = ThreadPoolExecutor(max_workers=_METADATA_MAX_WORKERS, thread_name_prefix="fetchly-ytmeta")
# yt-dlp stderr fragments (lowercase) meaning the source wants a signed-in
# session: private/login-gated content, or an anonymous request being blocked.
_AUTH_REQUIRED_MARKERS: Final[tuple[str, ...]] = (
    "login required",
    "login_required",
    "rate-limit reached",
    "not available, rate-limit",
    "cookies-from-browser or --cookies",
    "private video",
    "video is private",
    "you must be logged in",
    "log in to",
    "sign in to",
    "cannot parse data",
    "content isn't available",
    "content is not available",
    "requires authentication",
    "members-only",
    # Vimeo: password-protected, or private / embedding restricted.
    "protected by a password",
    "privacy settings, this video cannot be played",
)


def _read_yt_dlp_output(proc: subprocess.Popen[bytes]) -> tuple[bytes, bytes, int, bool]:
    """Drain yt-dlp pipes with bounded capture and a wall-clock timeout."""
    if proc.stdout is None or proc.stderr is None:
        raise RuntimeError("yt-dlp output pipes were not created")

    stdout = bytearray()
    stderr_tail = bytearray()
    too_large = False
    deadline = monotonic() + _SUBPROCESS_TIMEOUT_SECONDS

    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
        selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
        while selector.get_map():
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(proc.args, _SUBPROCESS_TIMEOUT_SECONDS)
            for key, _ in selector.select(remaining):
                chunk = key.fileobj.read1(64 * 1024)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                if key.data == "stdout":
                    available = _MAX_INFO_JSON_BYTES + 1 - len(stdout)
                    if available > 0:
                        stdout.extend(chunk[:available])
                    if len(stdout) > _MAX_INFO_JSON_BYTES and not too_large:
                        too_large = True
                        proc.kill()
                else:
                    stderr_tail.extend(chunk)
                    if len(stderr_tail) > _MAX_INFO_STDERR_BYTES:
                        del stderr_tail[:-_MAX_INFO_STDERR_BYTES]

    returncode = proc.wait(timeout=max(0.001, deadline - monotonic()))
    return bytes(stdout), bytes(stderr_tail), returncode, too_large


def is_auth_required_error(text: str) -> bool:
    """True when yt-dlp output says the media needs a login or cookies."""
    lowered = text.lower()
    return any(marker in lowered for marker in _AUTH_REQUIRED_MARKERS)


class AuthRequiredError(RuntimeError):
    """The source refused metadata because it is private or login-gated."""


class InfoPayload(TypedDict):
    title: str | None
    channel: str | None
    uploader: str | None
    duration: int | None
    view_count: int | None
    thumbnail: str | None
    formats: list[dict[str, Any]]
    unavailable: bool


def _url_for_log(url: str) -> str:
    """Strip query and fragment before a URL is logged (share links carry
    tracking and signed params).
    """
    try:
        parsed = urlsplit(url)
    except ValueError:
        return "<unparsable URL>"
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def _build_yt_dlp_cmd(url: str, *, player_client: str | None = None) -> list[str]:
    cmd = ["yt-dlp", "--no-playlist", "--skip-download", "--dump-single-json"]
    if player_client is not None:
        cmd.extend(["--extractor-args", f"youtube:player_client={player_client}"])
    cmd.extend(cookie_args_for_url(url))
    cmd.extend(source_args(url))
    return cmd


def _cache_bucket() -> int:
    return int(monotonic() // _CACHE_TTL_SECONDS)


def _non_negative_int(value: object) -> int | None:
    """Coerce a yt-dlp numeric field (often float, or a negative placeholder)
    to InfoPayload's ``int | None`` - callers gate on ``isinstance(x, int)``.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, float) and math.isfinite(value) and value >= 0:
        return int(value)
    return None


def _prune_info(info: dict[str, Any] | None) -> InfoPayload | None:
    """Keep only the metadata fields the API actually uses before caching."""
    if not isinstance(info, dict):
        return None

    raw_formats = info.get("formats")
    formats: list[dict[str, Any]] = []
    if isinstance(raw_formats, list):
        for fmt in raw_formats:
            if not isinstance(fmt, dict):
                continue
            formats.append(
                {
                    "format_id": fmt.get("format_id"),
                    "ext": fmt.get("ext"),
                    "vcodec": fmt.get("vcodec"),
                    "acodec": fmt.get("acodec"),
                    "height": fmt.get("height"),
                    "abr": fmt.get("abr"),
                    "filesize": fmt.get("filesize"),
                }
            )

    return {
        "title": info.get("title"),
        "channel": info.get("channel"),
        # Podcast extractors name the show only as "series".
        "uploader": info.get("uploader") or info.get("series"),
        "duration": _non_negative_int(info.get("duration")),
        "view_count": _non_negative_int(info.get("view_count")),
        "thumbnail": info.get("thumbnail"),
        "formats": formats,
        "unavailable": False,
    }


def _load_video_info_uncached(url: str) -> InfoPayload | None:
    """Load video metadata by shelling out to yt-dlp.

    Best-effort: extraction failures return None. Authentication failures after
    all configured player clients have been tried raise :class:`AuthRequiredError`.
    """
    player_clients: tuple[str | None, ...]
    if detect_platform(url) == "youtube":
        # Older yt-dlp releases can fail the default web client with
        # "The page needs to be reloaded". Android still provides metadata in
        # that case; newer releases continue to use the default client first.
        player_clients = (None, _YOUTUBE_FALLBACK_PLAYER_CLIENT)
    else:
        player_clients = (None,)

    auth_error: str | None = None
    for player_client in player_clients:
        info: InfoPayload | None = None

        try:
            cmd = _build_yt_dlp_cmd(url, player_client=player_client)
            with subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as proc:
                try:
                    stdout_bytes, stderr_bytes, returncode, too_large = _read_yt_dlp_output(proc)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                    logger.warning("yt-dlp subprocess timed out for %s", _url_for_log(url))
                    continue

            stdout_data = stdout_bytes.decode("utf-8", errors="replace")
            stderr_data = stderr_bytes.decode("utf-8", errors="replace")
            if too_large:
                logger.warning(
                    "yt-dlp metadata for %s exceeds the byte cap; ignoring",
                    _url_for_log(url),
                )
                continue
            if returncode == FILTERED_EXIT_CODE or (returncode != 0 and is_upcoming_error(stderr_data)):
                raise LivestreamError
            if returncode != 0:
                stderr = stderr_data[:500] if stderr_data else None
                logger.debug(
                    "yt-dlp subprocess extraction failed for %s: rc=%s stderr=%s",
                    _url_for_log(url),
                    returncode,
                    stderr,
                )
                if stderr_data and is_auth_required_error(stderr_data):
                    auth_error = stderr_data[:300]
                continue
            if stdout_data:
                parsed = json.loads(stdout_data)
                if isinstance(parsed, dict):
                    # A multi-media post comes wrapped even when limited to one item.
                    if parsed.get("_type") == "playlist" and parsed.get("entries"):
                        parsed = parsed["entries"][0]
                    info = _prune_info(parsed)
        except FileNotFoundError:
            # Startup checks for yt-dlp, so this should be unreachable; degrade
            # to None rather than raise past a best-effort caller.
            logger.error("yt-dlp command not found in PATH")
        except json.JSONDecodeError as exc:
            logger.debug(
                "yt-dlp subprocess returned invalid JSON for %s: %s",
                _url_for_log(url),
                exc,
            )
        except (OSError, UnicodeError) as exc:
            logger.warning("yt-dlp subprocess failed for %s: %s", _url_for_log(url), exc)

        if info is not None:
            return info

        if player_client is None and len(player_clients) > 1:
            logger.debug(
                "Retrying YouTube metadata extraction with %s client",
                _YOUTUBE_FALLBACK_PLAYER_CLIENT,
            )

    if auth_error is not None:
        # Raised only after every client failed; lru_cache does not store it.
        raise AuthRequiredError(auth_error)
    return None


@lru_cache(maxsize=_INFO_CACHE_MAXSIZE)
def _cached_load_video_info(normalized_url: str, cache_bucket: int) -> InfoPayload | None:
    _ = cache_bucket
    return _load_video_info_uncached(normalized_url)


def load_video_info(url: str) -> InfoPayload | None:
    """Load video metadata for a supported platform URL using yt-dlp.

    Re-enforces the platform allowlist here, since this is where the outbound
    request happens. Blocking; async callers use :func:`load_video_info_async`.
    """
    is_valid, error = validate_media_url(url)
    if not is_valid:
        logger.error("Refusing metadata extraction for unsupported URL: %s", error)
        return None

    normalized_url = normalize_info_url(url)
    return _cached_load_video_info(normalized_url, _cache_bucket())


async def load_video_info_async(url: str) -> InfoPayload | None:
    """Async wrapper around :func:`load_video_info`."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_METADATA_EXECUTOR, load_video_info, url)


def extract_video_meta(url: str) -> dict[str, object]:
    """Best-effort metadata for title + hover details.

    Returns ``video_title``, ``video_meta_hover``, ``duration_seconds`` (the
    source's own runtime, shown until ffprobe measures the finished file).
    """
    try:
        info = load_video_info(url)
    except AuthRequiredError, LivestreamError:
        info = None  # best-effort caller; the worker reports the failure
    if info is None:
        return {"video_title": None, "video_meta_hover": None, "duration_seconds": None}

    title = str(info.get("title") or "").strip()
    channel = str(info.get("channel") or "").strip()
    uploader = str(info.get("uploader") or "").strip()
    duration = info.get("duration")
    views = info.get("view_count")

    lines: list[str] = []
    if channel:
        lines.append(f"Channel: {channel}")
    if uploader:
        lines.append(f"Uploader: {uploader}")
    if isinstance(duration, int) and duration > 0:
        lines.append(f"Duration: {format_clock(duration)}")
    if isinstance(views, int) and views >= 0:
        lines.append(f"Views: {views:,}")

    return {
        "video_title": title or None,
        "video_meta_hover": " | ".join(lines) if lines else None,
        # load_video_info() normalizes this to a non-negative int or None.
        "duration_seconds": (duration if isinstance(duration, int) and duration > 0 else None),
    }


async def extract_video_meta_async(url: str) -> dict[str, object]:
    """Async wrapper around :func:`extract_video_meta`."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_METADATA_EXECUTOR, extract_video_meta, url)


def empty_info_payload() -> InfoPayload:
    """Return the canonical fallback payload when video metadata is unavailable."""
    return {
        "title": None,
        "channel": None,
        "uploader": None,
        "duration": None,
        "view_count": None,
        "thumbnail": None,
        "formats": [],
        "unavailable": True,
    }


def derive_media_types(formats: list[dict[str, Any]]) -> tuple[str, ...] | None:
    """Return the media types a format list offers, or None if it says nothing.

    Audio-only needs every stream to state ``vcodec: none``; an unknown video
    codec still counts as video. Entries with neither stream are storyboards.
    """
    codecs = [f.get("vcodec") for f in formats if not (f.get("vcodec") == "none" and f.get("acodec") == "none")]
    if not codecs:
        return None
    return ("audio",) if all(codec == "none" for codec in codecs) else ("video", "audio")
