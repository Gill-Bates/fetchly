#!/usr/bin/env python3
#
# app/utils/youtube.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""YouTube URL validation and normalization."""

import re
from urllib.parse import ParseResult, parse_qs, urlparse

_YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "www.youtu.be",
    }
)
_ZWSP_RE = re.compile(r"[\u200B-\u200D\uFEFF]")
_VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}", re.ASCII)


def strip_zwsp(text: str) -> str:
    return _ZWSP_RE.sub("", text)


def clean_pasted_url(url: str) -> str:
    """Undo common copy/paste damage: outer whitespace, HTML-escaped ``&``, zero-width chars."""
    return strip_zwsp(url.strip().replace("&amp;", "&"))


def _is_video_id(value: str) -> bool:
    """Return True if *value* is exactly a YouTube video ID.

    Only zero-width chars and whitespace are stripped; the ID is validated,
    never repaired (a repaired ID would diverge from the string the rest of
    the pipeline still carries).
    """
    return _VIDEO_ID_RE.fullmatch(strip_zwsp(value).strip()) is not None


def _is_youtube_host(host: str) -> bool:
    return host in _YOUTUBE_HOSTS


def _extract_video_id(parsed: ParseResult) -> str | None:
    """Return the validated video ID of a YouTube watch/short/embed/v/youtu.be URL, else ``None``."""
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    segments = path.strip("/").split("/") if path.strip("/") else []

    candidate = ""
    if host in {"youtu.be", "www.youtu.be"}:
        if len(segments) == 1:
            candidate = segments[0]
    elif _is_youtube_host(host):
        if path == "/watch":
            candidate = (parse_qs(parsed.query, keep_blank_values=False).get("v") or [""])[0]
        elif len(segments) == 2 and segments[0] in {"shorts", "embed", "v"}:
            candidate = segments[1]

    if not _is_video_id(candidate):
        return None
    return strip_zwsp(candidate).strip()


def validate_youtube_url(url: str) -> tuple[bool, str]:
    """Validate that a URL is a YouTube video URL. Returns ``(is_valid, error)``."""
    if not url or not isinstance(url, str):
        return False, "URL is required"

    url = clean_pasted_url(url)

    if not url:
        return False, "URL is required"

    if len(url) > 2048:
        return False, "URL is too long"

    # Case-insensitive to agree with platform.validate_media_url() (the gate
    # this sits behind); urlparse() lowercases scheme and host anyway.
    if not url.lower().startswith("https://"):
        return False, "URL must start with https://"

    try:
        parsed = urlparse(url)
    except ValueError:
        return False, "Invalid URL"

    if _extract_video_id(parsed) is not None:
        return True, ""

    return False, (
        "Invalid YouTube URL. Supported formats: youtube.com/watch?v=..., youtu.be/..., youtube.com/shorts/..."
    )


def normalize_info_url(url: str) -> str:
    """Reduce a YouTube URL to ``watch?v=<id>``, dropping playlist context
    that makes yt-dlp slower and flakier. Validate the URL first.
    """
    value = clean_pasted_url(url)
    try:
        parsed = urlparse(value)
    except ValueError:
        return value

    video_id = _extract_video_id(parsed)
    if video_id is None:
        return value
    return f"https://www.youtube.com/watch?v={video_id}"
