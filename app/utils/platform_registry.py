#!/usr/bin/env python3
#
# app/utils/platform_registry.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""The one definition of every supported media platform.

Backend modules derive their tables from :data:`PLATFORMS`; the browser gets the
generated ``app/static/js/platforms.js``. After changing an entry run::

    python -m app.utils.platform_registry > app/static/js/platforms.js

A new platform also needs a path validator in ``platform.py`` and its
``platform-pill`` styles. This module must not import other app modules.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from typing import Final

PLATFORM_YOUTUBE: Final = "youtube"
PLATFORM_TIKTOK: Final = "tiktok"
PLATFORM_INSTAGRAM: Final = "instagram"
PLATFORM_FACEBOOK: Final = "facebook"
PLATFORM_SOUNDCLOUD: Final = "soundcloud"
PLATFORM_MIXCLOUD: Final = "mixcloud"
PLATFORM_BANDCAMP: Final = "bandcamp"
PLATFORM_APPLE_PODCASTS: Final = "applepodcasts"
PLATFORM_VIMEO: Final = "vimeo"
PLATFORM_DAILYMOTION: Final = "dailymotion"
PLATFORM_REDDIT: Final = "reddit"
PLATFORM_TWITTER: Final = "twitter"
PLATFORM_TWITCH: Final = "twitch"

TIKTOK_SHORT_HOSTS: Final = frozenset({"vm.tiktok.com", "vt.tiktok.com"})
FACEBOOK_SHORT_HOSTS: Final = frozenset({"fb.watch", "www.fb.watch", "fb.gg", "www.fb.gg"})
SOUNDCLOUD_SHORT_HOST: Final = "on.soundcloud.com"


@dataclass(frozen=True)
class CookieSupport:
    """Cookie import for one platform; a platform without it has no cookie tile."""

    filename: str
    domains: tuple[str, ...]  # domains whose cookies may be stored in this jar
    primary_domain: str  # filed under this when the pasted source names none
    required: tuple[tuple[str, ...], ...]  # a session needs one name per group
    paste_example: str
    listing_order: int  # position in GET /api/cookies

    @property
    def site_url(self) -> str:
        return f"https://www.{self.primary_domain.lstrip('.')}"


@dataclass(frozen=True)
class Platform:
    """A supported platform. Hosts are an explicit allowlist, never a catch-all."""

    id: str
    name: str
    pill_label: str
    hosts: frozenset[str]
    # yt-dlp --use-extractors regexes; never list the generic extractor.
    extractors: tuple[str, ...]
    host_suffixes: tuple[str, ...] = ()  # each starts with "."
    # The browser preflight accepts exactly these instead of hosts and suffixes.
    client_hosts: frozenset[str] | None = None
    thumbnail_host_suffixes: tuple[str, ...] = ()  # CDNs the thumbnail proxy may fetch
    cookies: CookieSupport | None = None
    media_types: tuple[str, ...] = ("video", "audio")
    first_item_only: bool = False  # a post with several media yields only the first

    @property
    def audio_only(self) -> bool:
        return "video" not in self.media_types


# Order is the display order in messages and Settings.
PLATFORMS: Final[tuple[Platform, ...]] = (
    Platform(
        id=PLATFORM_YOUTUBE,
        name="YouTube",
        pill_label="YT",
        hosts=frozenset({"youtu.be", "youtube.com"}),
        extractors=("youtube",),
        host_suffixes=(".youtu.be", ".youtube.com"),
        client_hosts=frozenset(
            {"youtu.be", "www.youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
        ),
        cookies=CookieSupport(
            filename="youtube_cookies.txt",
            # YouTube auth cookies often live on google.com.
            domains=(".youtube.com", ".google.com"),
            primary_domain=".youtube.com",
            # Mirrors yt-dlp's _has_auth_cookies test (LOGIN_INFO + a SAPISID).
            required=(("LOGIN_INFO",), ("SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID")),
            paste_example="curl 'https://www.youtube.com/' -H 'cookie: SID=…; __Secure-3PSID=…'",
            listing_order=0,
        ),
    ),
    Platform(
        id=PLATFORM_TIKTOK,
        name="TikTok",
        pill_label="TikTok",
        hosts=frozenset({"tiktok.com"}),
        extractors=("tiktok", r"vm\.tiktok", "tiktok:live"),
        host_suffixes=(".tiktok.com",),
        thumbnail_host_suffixes=(
            ".tiktokcdn.com",
            ".tiktokcdn-us.com",
            ".ttwstatic.com",
            ".tiktokv.com",
            ".byteimg.com",
            ".ibyteimg.com",
            ".muscdn.com",
        ),
        cookies=CookieSupport(
            filename="tiktok_cookies.txt",
            domains=(".tiktok.com",),
            primary_domain=".tiktok.com",
            # yt-dlp's TikTok extractor reads sid_tt, not sessionid (set together).
            required=(("sid_tt",),),
            paste_example="curl 'https://www.tiktok.com/' -H 'cookie: sessionid=…; tt_csrf_token=…'",
            listing_order=2,
        ),
    ),
    Platform(
        id=PLATFORM_INSTAGRAM,
        name="Instagram",
        pill_label="Insta",
        hosts=frozenset({"instagram.com", "instagr.am", "www.instagr.am"}),
        extractors=("instagram",),
        host_suffixes=(".instagram.com",),
        thumbnail_host_suffixes=(".cdninstagram.com", ".fbcdn.net"),
        cookies=CookieSupport(
            filename="instagram_cookies.txt",
            domains=(".instagram.com",),
            primary_domain=".instagram.com",
            required=(("sessionid",),),
            paste_example="curl 'https://www.instagram.com/' -H 'cookie: sessionid=…; csrftoken=…'",
            listing_order=1,
        ),
    ),
    Platform(
        id=PLATFORM_FACEBOOK,
        name="Facebook",
        pill_label="FB",
        hosts=frozenset({"facebook.com", *FACEBOOK_SHORT_HOSTS}),
        extractors=("facebook", "facebook:reel"),
        host_suffixes=(".facebook.com",),
        thumbnail_host_suffixes=(".facebook.com", ".fbcdn.net"),
        cookies=CookieSupport(
            filename="facebook_cookies.txt",
            domains=(".facebook.com",),
            primary_domain=".facebook.com",
            required=(("c_user",), ("xs",)),
            paste_example="curl 'https://www.facebook.com/' -H 'cookie: c_user=…; xs=…'",
            listing_order=3,
        ),
    ),
    Platform(
        id=PLATFORM_SOUNDCLOUD,
        name="SoundCloud",
        pill_label="SC",
        hosts=frozenset({"soundcloud.com", "www.soundcloud.com", "m.soundcloud.com", SOUNDCLOUD_SHORT_HOST}),
        # Exact names only: "soundcloud:set", ":playlist" and ":user" must not match.
        extractors=("soundcloud",),
        thumbnail_host_suffixes=(".sndcdn.com",),
        media_types=("audio",),
    ),
    Platform(
        id=PLATFORM_MIXCLOUD,
        name="Mixcloud",
        pill_label="MC",
        hosts=frozenset({"mixcloud.com", "www.mixcloud.com", "m.mixcloud.com"}),
        extractors=("mixcloud",),
        thumbnail_host_suffixes=(".thumbnailer.mixcloud.com",),
        media_types=("audio",),
    ),
    Platform(
        id=PLATFORM_BANDCAMP,
        name="Bandcamp",
        pill_label="BC",
        hosts=frozenset(),
        extractors=("Bandcamp",),
        host_suffixes=(".bandcamp.com",),
        thumbnail_host_suffixes=(".bcbits.com",),
        media_types=("audio",),
    ),
    Platform(
        id=PLATFORM_APPLE_PODCASTS,
        name="Apple Podcasts",
        pill_label="AP",
        hosts=frozenset({"podcasts.apple.com"}),
        extractors=("apple:podcasts",),
        thumbnail_host_suffixes=(".mzstatic.com",),
        media_types=("audio",),
    ),
    Platform(
        id=PLATFORM_VIMEO,
        name="Vimeo",
        pill_label="VM",
        hosts=frozenset({"vimeo.com", "www.vimeo.com", "player.vimeo.com"}),
        # Exact name only: ":album", ":channel", ":user" and ":event" must not match.
        extractors=("vimeo",),
        thumbnail_host_suffixes=(".vimeocdn.com",),
    ),
    Platform(
        id=PLATFORM_DAILYMOTION,
        name="Dailymotion",
        pill_label="DM",
        hosts=frozenset({"dailymotion.com", "www.dailymotion.com", "dai.ly"}),
        extractors=("dailymotion",),
        thumbnail_host_suffixes=(".dmcdn.net",),
    ),
    Platform(
        id=PLATFORM_REDDIT,
        name="Reddit",
        pill_label="RD",
        hosts=frozenset({"reddit.com", "www.reddit.com", "old.reddit.com", "redd.it", "v.redd.it"}),
        extractors=("Reddit",),
        first_item_only=True,
    ),
    Platform(
        id=PLATFORM_TWITTER,
        name="X",
        pill_label="X",
        hosts=frozenset({"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}),
        # Exact name only: ":broadcast", ":spaces" and ":card" must not match.
        extractors=("twitter",),
        thumbnail_host_suffixes=(".pbs.twimg.com",),
        first_item_only=True,
    ),
    Platform(
        id=PLATFORM_TWITCH,
        name="Twitch",
        pill_label="TW",
        hosts=frozenset({"twitch.tv", "www.twitch.tv", "m.twitch.tv", "clips.twitch.tv"}),
        # "twitch:stream" and the channel listings must not match.
        extractors=("twitch:clips", "twitch:vod"),
        thumbnail_host_suffixes=(".static-cdn.jtvnw.net",),
    ),
)

_HOSTNAME_RE: Final = re.compile(r"[a-z0-9._-]+")
COOKIE_PLATFORMS: Final[tuple[Platform, ...]] = tuple(p for p in PLATFORMS if p.cookies)


def platform_for_host(host: str) -> Platform | None:
    """Return the platform owning a lowercase hostname, or None."""
    # urlsplit keeps "\\" and similar in a hostname, which would pass the suffix match.
    if not _HOSTNAME_RE.fullmatch(host):
        return None
    for platform in PLATFORMS:
        if host in platform.hosts or host.endswith(platform.host_suffixes):
            return platform
    return None


def get_platform(platform_id: str | None) -> Platform | None:
    """Return the platform with this identifier, or None."""
    return next((p for p in PLATFORMS if p.id == platform_id), None)


def platform_names_text(platforms: tuple[Platform, ...] = PLATFORMS) -> str:
    """Return the names as an English "or" list."""
    names = [p.name for p in platforms]
    if len(names) < 3:
        return " or ".join(names)
    return f"{', '.join(names[:-1])}, or {names[-1]}"


def render_client_module() -> str:
    """Return the source of ``app/static/js/platforms.js``."""
    entries = [
        {
            "id": p.id,
            "name": p.name,
            "pillLabel": p.pill_label,
            "mediaTypes": list(p.media_types),
            "hosts": sorted(p.hosts if p.client_hosts is None else p.client_hosts),
            "hostSuffixes": list(p.host_suffixes) if p.client_hosts is None else [],
            "cookies": {"siteUrl": p.cookies.site_url, "pasteExample": p.cookies.paste_example} if p.cookies else None,
        }
        for p in PLATFORMS
    ]
    body = json.dumps(entries, indent=4, ensure_ascii=False)
    return (
        "//\n"
        "// app/static/js/platforms.js\n"
        "// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates\n"
        "// SPDX-License-Identifier: MPL-2.0\n"
        "//\n"
        "\n"
        "// Generated from app/utils/platform_registry.py. Do not edit; regenerate with:\n"
        "// python -m app.utils.platform_registry > app/static/js/platforms.js\n"
        f"export const PLATFORMS = Object.freeze({body});\n"
    )


if __name__ == "__main__":
    sys.stdout.write(render_client_module())
