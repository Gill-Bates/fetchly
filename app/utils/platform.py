#!/usr/bin/env python3
#
# app/utils/platform.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Platform detection and URL validation for supported video sources.

The platform is derived *exclusively* from the URL — there are no UI toggles.
Which platforms exist is defined in ``platform_registry.py``; this module adds
each one's path grammar. All are extracted via yt-dlp.
"""

from __future__ import annotations

import re
from types import MappingProxyType
from typing import TYPE_CHECKING, Final
from urllib.parse import parse_qs, urlparse

from .platform_registry import (
    COOKIE_PLATFORMS,
    FACEBOOK_SHORT_HOSTS,
    PLATFORM_APPLE_PODCASTS,
    PLATFORM_BANDCAMP,
    PLATFORM_DAILYMOTION,
    PLATFORM_FACEBOOK,
    PLATFORM_INSTAGRAM,
    PLATFORM_MIXCLOUD,
    PLATFORM_REDDIT,
    PLATFORM_SOUNDCLOUD,
    PLATFORM_TIKTOK,
    PLATFORM_TWITCH,
    PLATFORM_TWITTER,
    PLATFORM_VIMEO,
    PLATFORM_YOUTUBE,
    PLATFORMS,
    SOUNDCLOUD_SHORT_HOST,
    TIKTOK_SHORT_HOSTS,
    platform_for_host,
)
from .youtube import clean_pasted_url, validate_youtube_url

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# Netscape cookie file names, keyed by platform. Read-only so a stray write
# cannot change which jar reaches yt-dlp.
PLATFORM_COOKIE_FILENAMES: Final[Mapping[str, str]] = MappingProxyType(
    {p.id: p.cookies.filename for p in sorted(COOKIE_PLATFORMS, key=lambda p: p.cookies.listing_order)}
)

# ASCII digits only; username must be non-empty after "@".
_TIKTOK_ID_RE = re.compile(r"^[0-9]{8,}$")
_TIKTOK_USERNAME_RE = re.compile(r"^@[A-Za-z0-9._]{1,24}$")
_TIKTOK_SHARE_CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")
# Facebook numeric object IDs; share/reel codes are alphanumeric instead.
_FACEBOOK_ID_RE = re.compile(r"^[0-9]{6,}$")
_FACEBOOK_CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")
# Story IDs are base64 of an internal token, so they may carry "=" padding -
# literal in a pasted URL, percent-encoded when the browser copied it.
_FACEBOOK_STORY_RE = re.compile(r"^[A-Za-z0-9_-]+(?:=|%3[Dd]){0,2}$")
_FACEBOOK_PAGE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]+$")
# First path segments that are site pages, not artists.
_SOUNDCLOUD_PAGES = frozenset(
    {
        "charts",
        "discover",
        "feed",
        "imprint",
        "jobs",
        "library",
        "logout",
        "messages",
        "mobile",
        "notifications",
        "pages",
        "people",
        "popular",
        "search",
        "settings",
        "signin",
        "stations",
        "stream",
        "tags",
        "terms-of-use",
        "upload",
        "you",
    }
)
# Second segments that are an artist's collections, not a track.
_SOUNDCLOUD_COLLECTIONS = frozenset(
    {
        "albums",
        "comments",
        "followers",
        "following",
        "likes",
        "playlists",
        "popular-tracks",
        "reposts",
        "sets",
        "spotlight",
        "toptracks",
        "tracks",
    }
)
_MIXCLOUD_PAGES = frozenset(
    {
        "categories",
        "dashboard",
        "discover",
        "genres",
        "live",
        "search",
        "select",
        "settings",
        "tag",
        "upload",
    }
)
_MIXCLOUD_COLLECTIONS = frozenset(
    {
        "favorites",
        "followers",
        "following",
        "listens",
        "playlists",
        "posts",
        "reposts",
        "select",
        "stream",
        "uploads",
    }
)
_BANDCAMP_HOST_RE = re.compile(r"^(?!www\.)[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.bandcamp\.com$")
_VIMEO_ID_RE = re.compile(r"^[0-9]{1,12}$")
_VIMEO_HASH_RE = re.compile(r"^[0-9a-f]{6,32}$")
# A title slug may follow the ID after an underscore.
_DAILYMOTION_VIDEO_RE = re.compile(r"^(x[a-z0-9]{1,15})(?:_[^/]*)?$")
_DAILYMOTION_SHORT_ID_RE = re.compile(r"^x[a-z0-9]{1,15}$")

_REDDIT_ID_RE = re.compile(r"^[a-z0-9]{4,13}$")
_TWITTER_USER_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_TWITTER_ID_RE = re.compile(r"^[0-9]{1,20}$")
_TWITCH_CHANNEL_RE = re.compile(r"^[A-Za-z0-9_]{1,25}$")

_APPLE_ID_RE = re.compile(r"^id[0-9]+$")
_APPLE_COUNTRY_RE = re.compile(r"^[a-z]{2}$")
_APPLE_EPISODE_RE = re.compile(r"^[0-9]+$")


def _clean_url(url: str | None) -> str:
    if not url or not isinstance(url, str):
        return ""
    return clean_pasted_url(url)


def detect_platform(url: str | None) -> str | None:
    """Return the platform identifier for a URL, or None if unsupported.

    Detection is host-based and case-insensitive. Subdomains (www, m, vm, vt,
    music, …) are matched via suffix checks.
    """
    value = _clean_url(url)
    if not value or not value.lower().startswith(("http://", "https://")):
        return None

    try:
        host = (urlparse(value).hostname or "").lower()
    except ValueError:
        return None

    if not host:
        return None

    platform = platform_for_host(host)
    return platform.id if platform else None


def platform_label(platform: str | None) -> str:
    """Return the short pill label for a platform identifier (default: empty)."""
    return next((p.pill_label for p in PLATFORMS if p.id == platform), "")


def _validate_tiktok_url(url: str) -> tuple[bool, str]:
    """Conservative structural validation for TikTok media/share URLs."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    segments = _path_segments(parsed.path)

    if not segments:
        return (
            False,
            "Invalid TikTok URL. Expected a TikTok video, photo, or share link.",
        )

    # Long form: /@user/video/<id> and /@user/photo/<id>
    if (
        len(segments) == 3
        and _TIKTOK_USERNAME_RE.fullmatch(segments[0])
        and segments[1] in {"video", "photo"}
        and _TIKTOK_ID_RE.fullmatch(segments[2])
    ):
        return True, ""

    # Share hosts: vm.tiktok.com/<code>, vt.tiktok.com/<code>
    if host in TIKTOK_SHORT_HOSTS and len(segments) == 1 and _TIKTOK_SHARE_CODE_RE.fullmatch(segments[0]):
        return True, ""

    # Redirect/share path: /t/<code>
    if (
        host in {"tiktok.com", "www.tiktok.com"}
        and len(segments) == 2
        and segments[0] == "t"
        and _TIKTOK_SHARE_CODE_RE.fullmatch(segments[1])
    ):
        return True, ""

    return False, "Invalid TikTok URL. Expected a TikTok video, photo, or share link."


def _validate_instagram_url(url: str) -> tuple[bool, str]:
    """Light structural check for Instagram post/reel URLs."""
    parsed = urlparse(url)
    segments = _path_segments(parsed.path)
    # Accept /p/<code>, /reel/<code>, /tv/<code>.
    if len(segments) == 2 and segments[0] in {"p", "reel", "tv"} and re.fullmatch(r"[A-Za-z0-9_-]+", segments[1]):
        return True, ""
    return (
        False,
        "Invalid Instagram URL. Expected an instagram.com post, reel, or tv link.",
    )


def _validate_facebook_url(url: str) -> tuple[bool, str]:
    """Light structural check for Facebook video/reel/share URLs.

    Facebook's URL space is irregular (many forms reach the same video), so
    this only rejects shapes that are clearly not a single video; yt-dlp
    resolves the rest.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    segments = _path_segments(parsed.path)
    error = "Invalid Facebook URL. Expected a Facebook video, reel, story, or share link."

    # Short share hosts: fb.watch/<code>, fb.gg/<code>
    if host in FACEBOOK_SHORT_HOSTS:
        if len(segments) >= 1 and _FACEBOOK_CODE_RE.fullmatch(segments[0]):
            return True, ""
        return False, error

    if not segments:
        return False, error

    # /watch/?v=<id>, /watch?v=<id> and the legacy /video.php?v=<id>
    if segments[0] in {"watch", "video.php"}:
        video_id = (parse_qs(parsed.query, keep_blank_values=False).get("v") or [""])[0].strip()
        if _FACEBOOK_ID_RE.fullmatch(video_id):
            return True, ""
        return False, error

    # /reel/<id>
    if segments[0] == "reel" and len(segments) >= 2 and _FACEBOOK_CODE_RE.fullmatch(segments[1]):
        return True, ""

    # /stories/<set id> and /stories/<set id>/<story id>
    if segments[0] == "stories":
        if (
            len(segments) >= 2
            and _FACEBOOK_ID_RE.fullmatch(segments[1])
            and (len(segments) == 2 or _FACEBOOK_STORY_RE.fullmatch(segments[2]))
        ):
            return True, ""
        return False, error

    # /share/v/<code>, /share/r/<code>
    if segments[0] == "share" and len(segments) >= 3 and segments[1] in {"v", "r"}:
        if _FACEBOOK_CODE_RE.fullmatch(segments[2]):
            return True, ""
        return False, error

    # Page permalinks: /<page>/videos/<id> and /<page>/videos/<slug>/<id>
    if (
        len(segments) >= 3
        and segments[1] == "videos"
        and _FACEBOOK_PAGE_RE.fullmatch(segments[0])
        and _FACEBOOK_CODE_RE.fullmatch(segments[-1])
    ):
        return True, ""

    return False, error


def _path_segments(path: str) -> list[str]:
    return [seg for seg in (path or "").strip("/").split("/") if seg]


def _is_artist_item(segments: list[str], pages: frozenset[str], collections: frozenset[str]) -> bool:
    """True for ``/<artist>/<slug>`` outside the reserved names."""
    return (
        len(segments) == 2
        and all(_SLUG_RE.fullmatch(seg) for seg in segments)
        and segments[0].lower() not in pages
        and segments[1].lower() not in collections
    )


def _validate_soundcloud_url(url: str) -> tuple[bool, str]:
    """A single track, or a short link whose target is checked after redirecting."""
    segments = _path_segments(urlparse(url).path)
    if (urlparse(url).hostname or "").lower() == SOUNDCLOUD_SHORT_HOST:
        if len(segments) == 1 and _SLUG_RE.fullmatch(segments[0]):
            return True, ""
    elif _is_artist_item(segments, _SOUNDCLOUD_PAGES, _SOUNDCLOUD_COLLECTIONS):
        return True, ""
    return False, "Invalid SoundCloud URL. Expected a link to a single public track."


def _validate_mixcloud_url(url: str) -> tuple[bool, str]:
    if _is_artist_item(_path_segments(urlparse(url).path), _MIXCLOUD_PAGES, _MIXCLOUD_COLLECTIONS):
        return True, ""
    return False, "Invalid Mixcloud URL. Expected a link to a single show."


def _validate_bandcamp_url(url: str) -> tuple[bool, str]:
    segments = _path_segments(urlparse(url).path)
    if (
        _BANDCAMP_HOST_RE.fullmatch((urlparse(url).hostname or "").lower())
        and len(segments) == 2
        and segments[0] == "track"
        and _SLUG_RE.fullmatch(segments[1])
    ):
        return True, ""
    return False, "Invalid Bandcamp URL. Expected an artist.bandcamp.com/track/ link."


def vimeo_video_ref(url: str) -> tuple[str, str | None] | None:
    """Return (video ID, unlisted hash or None) of a single-video link, else None."""
    parsed = urlparse(url)
    segments = _path_segments(urlparse(url).path)
    if (parsed.hostname or "").lower() == "player.vimeo.com":
        if len(segments) != 2 or segments[0] != "video":
            return None
        segments = segments[1:]
    if len(segments) not in (1, 2) or not _VIMEO_ID_RE.fullmatch(segments[0]):
        return None
    video_hash = segments[1] if len(segments) == 2 else (parse_qs(parsed.query).get("h") or [None])[0]
    if video_hash is not None and not _VIMEO_HASH_RE.fullmatch(video_hash):
        return None
    return segments[0], video_hash


def dailymotion_video_id(url: str) -> str | None:
    """Return the video ID of a single-video link, else None."""
    segments = _path_segments(urlparse(url).path)
    if (urlparse(url).hostname or "").lower() == "dai.ly":
        return segments[0] if len(segments) == 1 and _DAILYMOTION_SHORT_ID_RE.fullmatch(segments[0]) else None
    if len(segments) != 2 or segments[0] != "video":
        return None
    match = _DAILYMOTION_VIDEO_RE.fullmatch(segments[1])
    return match.group(1) if match else None


def apple_episode_ref(url: str) -> tuple[str, str] | None:
    """Return (show path, episode ID) of a single-episode link, else None."""
    parsed = urlparse(url)
    segments = _path_segments(urlparse(url).path)
    rest = segments[1:] if segments and _APPLE_COUNTRY_RE.fullmatch(segments[0]) else segments
    episode = (parse_qs(parsed.query).get("i") or [""])[0]
    if len(rest) not in (2, 3) or rest[0] != "podcast" or not _APPLE_ID_RE.fullmatch(rest[-1]):
        return None
    if not _APPLE_EPISODE_RE.fullmatch(episode):
        return None
    return "/" + "/".join(segments), episode


def _validate_apple_podcasts_url(url: str) -> tuple[bool, str]:
    if apple_episode_ref(url):
        return True, ""
    return False, "Invalid Apple Podcasts URL. Expected a link to a single episode (.../id<show>?i=<episode>)."


def _validate_vimeo_url(url: str) -> tuple[bool, str]:
    if vimeo_video_ref(url):
        return True, ""
    return False, "Invalid Vimeo URL. Expected a link to a single video."


def _validate_dailymotion_url(url: str) -> tuple[bool, str]:
    if dailymotion_video_id(url):
        return True, ""
    return False, "Invalid Dailymotion URL. Expected a dailymotion.com/video/ or dai.ly link."


def _is_reddit_post(segments: list[str]) -> bool:
    """``[r|user/<name>/]comments/<id>[/<slug>]``; comment permalinks are not posts."""
    if len(segments) > 2 and segments[0] in {"r", "user"}:
        segments = segments[2:]
    return len(segments) in (2, 3) and segments[0] == "comments" and bool(_REDDIT_ID_RE.fullmatch(segments[1]))


def _validate_reddit_url(url: str) -> tuple[bool, str]:
    host = (urlparse(url).hostname or "").lower()
    segments = _path_segments(urlparse(url).path)
    if host in {"redd.it", "v.redd.it"}:
        valid = len(segments) == 1 and bool(_REDDIT_ID_RE.fullmatch(segments[0]))
    else:
        # /video/<id> is where v.redd.it redirects to.
        valid = _is_reddit_post(segments) or (
            len(segments) == 2 and segments[0] == "video" and bool(_REDDIT_ID_RE.fullmatch(segments[1]))
        )
    if valid:
        return True, ""
    return False, "Invalid Reddit URL. Expected a link to a single post, redd.it or v.redd.it."


def twitter_status_path(url: str) -> str | None:
    """Return the canonical path of a single status link, else None."""
    segments = _path_segments(urlparse(url).path)
    media: list[str] = []
    if len(segments) > 3 and segments[-2] in {"video", "photo"} and segments[-1] in {"1", "2", "3", "4"}:
        segments, media = segments[:-2], segments[-2:]
    if segments[:2] == ["i", "web"]:
        segments = ["i", *segments[2:]]
    if len(segments) != 3 or segments[1] != "status":
        return None
    if not (_TWITTER_USER_RE.fullmatch(segments[0]) and _TWITTER_ID_RE.fullmatch(segments[2])):
        return None
    # A /photo/ index would ask yt-dlp for a picture, so only /video/ is kept.
    return "/" + "/".join(segments + (media if media[:1] == ["video"] else []))


def _validate_twitter_url(url: str) -> tuple[bool, str]:
    if twitter_status_path(url):
        return True, ""
    return False, "Invalid X URL. Expected a link to a single post (x.com/<user>/status/<id>)."


def _validate_twitch_url(url: str) -> tuple[bool, str]:
    segments = _path_segments(urlparse(url).path)
    if (urlparse(url).hostname or "").lower() == "clips.twitch.tv":
        valid = len(segments) == 1 and segments[0] != "embed" and bool(_SLUG_RE.fullmatch(segments[0]))
    elif len(segments) == 2:
        valid = segments[0] == "videos" and bool(_TWITTER_ID_RE.fullmatch(segments[1]))
    else:
        valid = (
            len(segments) == 3
            and bool(_TWITCH_CHANNEL_RE.fullmatch(segments[0]))
            and segments[1] == "clip"
            and bool(_SLUG_RE.fullmatch(segments[2]))
        )
    if valid:
        return True, ""
    return False, "Invalid Twitch URL. Expected a clip or a finished video (VOD); live channels are not supported."


_PATH_VALIDATORS: Final[Mapping[str, Callable[[str], tuple[bool, str]]]] = MappingProxyType(
    {
        PLATFORM_YOUTUBE: validate_youtube_url,
        PLATFORM_TIKTOK: _validate_tiktok_url,
        PLATFORM_INSTAGRAM: _validate_instagram_url,
        PLATFORM_FACEBOOK: _validate_facebook_url,
        PLATFORM_SOUNDCLOUD: _validate_soundcloud_url,
        PLATFORM_MIXCLOUD: _validate_mixcloud_url,
        PLATFORM_BANDCAMP: _validate_bandcamp_url,
        PLATFORM_APPLE_PODCASTS: _validate_apple_podcasts_url,
        PLATFORM_VIMEO: _validate_vimeo_url,
        PLATFORM_DAILYMOTION: _validate_dailymotion_url,
        PLATFORM_REDDIT: _validate_reddit_url,
        PLATFORM_TWITTER: _validate_twitter_url,
        PLATFORM_TWITCH: _validate_twitch_url,
    }
)
# A registered host without a path grammar must never reach yt-dlp.
if set(_PATH_VALIDATORS) != {p.id for p in PLATFORMS}:
    raise RuntimeError("Every registered platform needs exactly one path validator")


def validate_media_url(url: str | None) -> tuple[bool, str]:
    """Validate a URL against all supported platforms. Returns ``(is_valid,
    error_message)``; the message is empty when valid.
    """
    if not url or not isinstance(url, str):
        return False, "URL is required"

    value = _clean_url(url)
    if not value:
        return False, "URL is required"
    if len(value) > 2048:
        return False, "URL is too long"
    if not value.lower().startswith("https://"):
        return False, "URL must start with https://"

    try:
        parsed = urlparse(value)
        port = parsed.port
    except ValueError:
        return False, "Invalid URL"

    # yt-dlp gets platform cookies for this URL, so the submitted URL must be
    # plain HTTPS on the default port with no embedded credentials. Redirect
    # targets are not constrained here.
    if parsed.username is not None or parsed.password is not None:
        return False, "URL must not contain credentials"
    if port not in (None, 443):
        return False, "URL must not use a custom port"

    platform = detect_platform(value)
    if platform is not None:
        return _PATH_VALIDATORS[platform](value)

    names = ", ".join(p.name for p in PLATFORMS)
    return False, f"Unsupported URL. Supported platforms: {names}."
