#!/usr/bin/env python3
#
# app/utils/ytdlp.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""The restrictions every yt-dlp call on a user URL runs under.

The URL allowlist only sees the submitted URL, so yt-dlp is limited to the
platform's own extractors: a redirect or embed cannot reach the generic one.
Links that only the generic extractor understood are rewritten or resolved here.
"""

from __future__ import annotations

import logging
from http.cookiejar import LoadError, MozillaCookieJar
from typing import Final
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit

import httpx

from .cookie_args import cookie_args_for_url
from .platform import dailymotion_video_id, twitter_status_path, validate_media_url, vimeo_video_ref
from .platform_registry import (
    PLATFORM_DAILYMOTION,
    PLATFORM_FACEBOOK,
    PLATFORM_INSTAGRAM,
    PLATFORM_REDDIT,
    PLATFORM_SOUNDCLOUD,
    PLATFORM_TIKTOK,
    PLATFORM_TWITCH,
    PLATFORM_TWITTER,
    PLATFORM_VIMEO,
    Platform,
    platform_for_host,
)
from .youtube import clean_pasted_url, normalize_info_url

logger = logging.getLogger(__name__)

# yt-dlp exits with this code when --break-match-filters rejects the video.
FILTERED_EXIT_CODE: Final = 101
# post_live (ended, still processing) counts as finished.
_NOT_LIVE_FILTER: Final = "!is_live & live_status!=?is_upcoming"
LIVESTREAM_MESSAGE: Final = (
    "Livestreams and scheduled premieres are not supported. Try again once the recording is available."
)
# Upcoming events fail inside the extractor, before the match filter runs.
_UPCOMING_MARKERS: Final = ("this live event will begin", "premieres in", "premiere will begin")

_TIKTOK_SHORT_HOSTS: Final = frozenset({"vm.tiktok.com", "vt.tiktok.com"})
_FACEBOOK_SHORT_HOSTS: Final = frozenset({"fb.watch", "www.fb.watch", "fb.gg", "www.fb.gg"})
_FACEBOOK_REDIRECT_PATHS: Final = ("/share/", "/stories/")
_SOUNDCLOUD_SHORT_HOST: Final = "on.soundcloud.com"
_MAX_REDIRECTS: Final = 5
_RESOLVE_TIMEOUT_SECONDS: Final = 10.0
_RESOLVE_USER_AGENT: Final = "facebookexternalhit/1.1"


class LivestreamError(RuntimeError):
    """The source is a running or scheduled livestream."""

    def __init__(self) -> None:
        super().__init__(LIVESTREAM_MESSAGE)


def is_upcoming_error(text: str) -> bool:
    """True when yt-dlp output says the event has not started yet."""
    lowered = text.lower()
    return any(marker in lowered for marker in _UPCOMING_MARKERS)


def _platform_of(url: str) -> Platform | None:
    """Return the platform of a plain HTTPS URL on the default port, else None."""
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
            return None
    except ValueError:
        return None
    return platform_for_host((parts.hostname or "").lower())


def _needs_resolving(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if host == "v.redd.it" or (host.endswith("reddit.com") and parts.path.startswith("/video/")):
        return True
    if host == _SOUNDCLOUD_SHORT_HOST:
        return True
    return host in _FACEBOOK_SHORT_HOSTS or parts.path.startswith(_FACEBOOK_REDIRECT_PATHS)


def _load_cookies(url: str) -> MozillaCookieJar | None:
    args = cookie_args_for_url(url)
    if not args:
        return None
    jar = MozillaCookieJar(args[1])
    try:
        jar.load(ignore_discard=True, ignore_expires=True)
    except (OSError, LoadError) as exc:
        logger.warning("Could not load cookies for link resolution: %s", exc)
        return None
    for cookie in jar:
        # Expiry 0 marks a session cookie in Netscape files; cookiejar would drop it.
        if cookie.expires == 0:
            cookie.expires = None
    return jar


def _redirect_target(current: str, location: str) -> str:
    target = urljoin(current, location)
    parts = urlsplit(target)
    # A login wall carries the real destination in ?next=.
    if parts.path.startswith("/login"):
        return (parse_qs(parts.query).get("next") or [""])[0]
    return target


def _resolve_link(url: str, owner: Platform) -> str:
    """Follow redirects that stay on the platform until the link names the media.

    Best-effort: returns the last on-platform URL, which yt-dlp then rejects
    if none of the platform's extractors matches it.
    """
    current = url
    try:
        with httpx.Client(
            cookies=_load_cookies(url),
            # Reddit redirects any client, so it gets httpx's own User-Agent.
            headers={} if owner.id == PLATFORM_REDDIT else {"User-Agent": _RESOLVE_USER_AGENT},
            timeout=_RESOLVE_TIMEOUT_SECONDS,
        ) as client:
            for _ in range(_MAX_REDIRECTS):
                if not _needs_resolving(current):
                    break
                with client.stream("GET", current, follow_redirects=False) as response:
                    location = response.headers.get("location")
                if not location:
                    break
                target = _redirect_target(current, location)
                platform = _platform_of(target)
                if platform is None or platform.id != owner.id:
                    logger.warning("%s link redirected outside the platform; not following", owner.name)
                    break
                # A SoundCloud short link may point at a set, which must not reach yt-dlp.
                if owner.id == PLATFORM_SOUNDCLOUD and not validate_media_url(target)[0]:
                    logger.warning("SoundCloud short link does not lead to a single track")
                    break
                if owner.id == PLATFORM_REDDIT and not validate_media_url(target)[0]:
                    logger.warning("Reddit link does not lead to a single post")
                    break
                current = target
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        logger.warning("Could not resolve %s link: %s", owner.name, exc)
    return current


def _canonical_url(url: str, platform: Platform) -> str:
    """Rewrite an accepted URL into a form the platform's extractors match."""
    value = normalize_info_url(clean_pasted_url(url))
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    path = parts.path
    if platform.id == PLATFORM_TIKTOK:
        if host not in _TIKTOK_SHORT_HOSTS:
            host = "www.tiktok.com"
        # TikTok serves photo posts under the same ID on the video route.
        path = path.replace("/photo/", "/video/", 1)
    elif platform.id == PLATFORM_INSTAGRAM:
        host = "www.instagram.com"
    elif platform.id == PLATFORM_VIMEO and (ref := vimeo_video_ref(value)):
        # vimeo.com pages demand a login from yt-dlp; the player serves public videos without one.
        video_id, video_hash = ref
        query = f"?h={video_hash}" if video_hash else ""
        return f"https://player.vimeo.com/video/{video_id}{query}"
    elif platform.id == PLATFORM_DAILYMOTION and (video_id := dailymotion_video_id(value)):
        # Dropping the query keeps ?playlist= from turning the job into a playlist.
        return f"https://www.dailymotion.com/video/{video_id}"
    elif platform.id == PLATFORM_TWITTER and (status_path := twitter_status_path(value)):
        return f"https://x.com{status_path}"
    elif platform.id == PLATFORM_TWITCH:
        host = "clips.twitch.tv" if host == "clips.twitch.tv" else "www.twitch.tv"
        return urlunsplit(("https", host, path, "", ""))
    elif platform.id == PLATFORM_REDDIT:
        if host == "redd.it":
            return f"https://www.reddit.com/comments/{path.strip('/')}"
        if _needs_resolving(value):
            value = _resolve_link(value, platform)
            parts = urlsplit(value)
        if parts.hostname == "v.redd.it":
            return value
        return urlunsplit(("https", "www.reddit.com", parts.path, "", ""))
    elif platform.id in {PLATFORM_FACEBOOK, PLATFORM_SOUNDCLOUD} and _needs_resolving(value):
        return _resolve_link(value, platform)
    else:
        return value
    return urlunsplit(("https", host, path, parts.query, parts.fragment))


def source_args(url: str) -> list[str]:
    """Return the closing arguments of a yt-dlp command for a user URL.

    Raises:
        ValueError: The URL is not a supported platform URL.
    """
    is_valid, error = validate_media_url(url)
    platform = _platform_of(clean_pasted_url(url)) if is_valid else None
    if platform is None:
        raise ValueError(error or "Unsupported URL")
    return [
        *(("--playlist-items", "1") if platform.first_item_only else ()),
        "--use-extractors",
        ",".join(platform.extractors),
        "--break-match-filters",
        _NOT_LIVE_FILTER,
        "--",
        _canonical_url(url, platform),
    ]
