#!/usr/bin/env python3
#
# tests/test_media_url_contract.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Authoritative media-URL acceptance corpus.

``app/utils/platform.py`` is the single authority for which media URLs are
accepted. This corpus pins that decision across the YouTube, TikTok, Instagram
and Facebook grammars plus the cross-cutting rejections (scheme, credentials,
custom port, copy/paste damage). The frontend preflight in
``app/static/js/utils.js`` deliberately does not reproduce this grammar; this
corpus is what guards the server contract the preflight defers to, so it must
not change when the frontend is reduced to a cheap host/scheme check.
"""

import re
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import httpx2

from app.utils import db
from app.utils.platform import (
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
    detect_platform,
    validate_media_url,
)
from app.utils.platform_registry import PLATFORMS, render_client_module
from app.utils.youtube import normalize_info_url
from app.utils.ytdlp import LIVESTREAM_MESSAGE, LivestreamError, source_args
from app.workers import worker
from tests._support import WebAppTestCase

# Known-valid URLs, grouped so a failure names the grammar at fault.
VALID_BY_PLATFORM: dict[str, tuple[str, ...]] = {
    PLATFORM_YOUTUBE: (
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com/watch?v=dQw4w9WgXcQ",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL0000000000",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ?feature=share",
        "https://www.youtube.com/embed/dQw4w9WgXcQ",
        "https://www.youtube.com/v/dQw4w9WgXcQ",
    ),
    PLATFORM_TIKTOK: (
        "https://www.tiktok.com/@someuser/video/1234567890123456789",
        "https://www.tiktok.com/@some.user_1/photo/1234567890123456789",
        "https://vm.tiktok.com/ZMabc123/",
        "https://vt.tiktok.com/ZMabc123/",
        "https://www.tiktok.com/t/ZMabc123/",
    ),
    PLATFORM_INSTAGRAM: (
        "https://www.instagram.com/p/Cabcdef1234/",
        "https://www.instagram.com/reel/Cabcdef1234/",
        "https://www.instagram.com/tv/Cabcdef1234/",
    ),
    PLATFORM_FACEBOOK: (
        "https://www.facebook.com/watch/?v=1234567890",
        "https://www.facebook.com/watch?v=1234567890",
        "https://www.facebook.com/video.php?v=1234567890",
        "https://www.facebook.com/reel/1234567890",
        "https://www.facebook.com/stories/122108714109304856",
        (
            "https://www.facebook.com/stories/122108714109304856/"
            "UzpfSVNDOjQ3MzkzMzkwNDk3MjQ0NDk=/?view_single=1&source=shared_permalink"
        ),
        "https://www.facebook.com/share/v/abcDEF123/",
        "https://www.facebook.com/share/r/abcDEF123/",
        "https://fb.watch/abcDEF123/",
        "https://www.facebook.com/somepage/videos/1234567890",
        "https://www.facebook.com/somepage/videos/some-slug/1234567890",
    ),
    PLATFORM_SOUNDCLOUD: (
        "https://soundcloud.com/forss/flickermood",
        "https://m.soundcloud.com/forss/flickermood?in=forss/sets/soulhack",
        "https://on.soundcloud.com/zm7BCOajdkkgYf1XVZ",
    ),
    PLATFORM_MIXCLOUD: ("https://www.mixcloud.com/NTSRadio/field-work-10th-december-2022/",),
    PLATFORM_APPLE_PODCASTS: (
        "https://podcasts.apple.com/us/podcast/the-daily/id1200361736?i=1000807621699&uo=4",
        "https://podcasts.apple.com/podcast/the-daily/id1200361736?i=1000807621699",
        "https://podcasts.apple.com/de/podcast/id1200361736?l=en&i=1000807408617",
    ),
    PLATFORM_BANDCAMP: ("https://youtube-dl.bandcamp.com/track/youtube-dl-test-song",),
    PLATFORM_VIMEO: (
        "https://vimeo.com/76979871",
        "https://player.vimeo.com/video/76979871",
        "https://vimeo.com/160743502/abd0e13fb4",
        "https://vimeo.com/160743502?h=abd0e13fb4",
    ),
    PLATFORM_DAILYMOTION: (
        "https://www.dailymotion.com/video/x5kesuj",
        "https://dai.ly/x5kesuj",
        "https://www.dailymotion.com/video/x5kesuj?playlist=x3ecp3",
    ),
    PLATFORM_REDDIT: (
        "https://www.reddit.com/r/videos/comments/6rrwyj/that_small_heart_attack/",
        "https://old.reddit.com/user/someone/comments/nip71r",
        "https://redd.it/6rrwyj",
        "https://v.redd.it/zv89llsvexdz",
    ),
    PLATFORM_TWITTER: (
        "https://x.com/historyinmemes/status/1790637656616943991",
        "https://twitter.com/i/web/status/910031516746514432",
        "https://x.com/CTVJLaidlaw/status/1600649710662213632/video/2",
    ),
    PLATFORM_TWITCH: (
        "https://clips.twitch.tv/FaintLightGullWholeWheat",
        "https://www.twitch.tv/xqc/clip/CulturedAmazingKuduDatSheffy-TiZ_-ixAGYR3y2Uy",
        "https://www.twitch.tv/videos/1536751224",
    ),
}

# Known-invalid URLs paired with a fragment of the authoritative error message.
INVALID_WITH_MESSAGE: tuple[tuple[str, str], ...] = (
    # Cross-cutting rejections (scheme / credentials / port / shape).
    ("", "URL is required"),
    ("http://www.youtube.com/watch?v=dQw4w9WgXcQ", "must start with https://"),
    ("https://user:pass@www.youtube.com/watch?v=dQw4w9WgXcQ", "must not contain credentials"),
    ("https://www.youtube.com:8443/watch?v=dQw4w9WgXcQ", "must not use a custom port"),
    ("https://example.com/watch?v=dQw4w9WgXcQ", "Unsupported URL"),
    # Per-platform grammar rejections.
    ("https://www.youtube.com/watch?v=tooshort", "Invalid YouTube URL"),
    ("https://www.youtube.com/shorts", "Invalid YouTube URL"),
    ("https://www.tiktok.com/@someuser/video/abc", "Invalid TikTok URL"),
    ("https://www.tiktok.com/@someuser", "Invalid TikTok URL"),
    ("https://www.instagram.com/p/", "Invalid Instagram URL"),
    ("https://www.instagram.com/someuser", "Invalid Instagram URL"),
    ("https://www.facebook.com/watch?v=abc", "Invalid Facebook URL"),
    ("https://www.facebook.com/stories/not-a-set-id", "Invalid Facebook URL"),
    ("https://soundcloud.com/forss", "Invalid SoundCloud URL"),
    ("https://soundcloud.com/forss/sets/soulhack", "Invalid SoundCloud URL"),
    ("https://soundcloud.com/forss/likes", "Invalid SoundCloud URL"),
    ("https://soundcloud.com/forss/albums", "Invalid SoundCloud URL"),
    ("https://soundcloud.com/discover/sets", "Invalid SoundCloud URL"),
    ("https://on.soundcloud.com/a/b", "Invalid SoundCloud URL"),
    ("https://api.soundcloud.com/forss/flickermood", "Unsupported URL"),
    ("https://www.mixcloud.com/NTSRadio/", "Invalid Mixcloud URL"),
    ("https://www.mixcloud.com/NTSRadio/uploads/", "Invalid Mixcloud URL"),
    ("https://www.mixcloud.com/NTSRadio/playlists/nts-berlin-atonal/", "Invalid Mixcloud URL"),
    ("https://podcasts.apple.com/us/podcast/the-daily/id1200361736", "Invalid Apple Podcasts URL"),
    ("https://podcasts.apple.com/us/podcast/the-daily/id1200361736?i=abc", "Invalid Apple Podcasts URL"),
    ("https://podcasts.apple.com/us/channel/x/id6442524201?i=1", "Invalid Apple Podcasts URL"),
    ("https://podcasts.apple.com/us/artist/x/id121664449?i=1", "Invalid Apple Podcasts URL"),
    ("https://music.apple.com/us/album/x/id1?i=2", "Unsupported URL"),
    ("https://embed.podcasts.apple.com/us/podcast/x/id1?i=2", "Unsupported URL"),
    ("https://youtube-dl.bandcamp.com/album/some-album", "Invalid Bandcamp URL"),
    ("https://youtube-dl.bandcamp.com/", "Invalid Bandcamp URL"),
    ("https://a.b.bandcamp.com/track/x", "Invalid Bandcamp URL"),
    ("https://www.bandcamp.com/track/x", "Invalid Bandcamp URL"),
    ("https://bandcamp.com/track/x", "Unsupported URL"),
    ("https://music.example.com/track/x", "Unsupported URL"),
    ("https://vimeo.com/album/2632481", "Invalid Vimeo URL"),
    ("https://vimeo.com/showcase/2632481", "Invalid Vimeo URL"),
    ("https://vimeo.com/channels/staffpicks", "Invalid Vimeo URL"),
    ("https://vimeo.com/channels/staffpicks/76979871", "Invalid Vimeo URL"),
    ("https://vimeo.com/someuser", "Invalid Vimeo URL"),
    ("https://vimeo.com/event/123456", "Invalid Vimeo URL"),
    ("https://vimeo.com/76979871/videos", "Invalid Vimeo URL"),
    ("https://player.vimeo.com/76979871", "Invalid Vimeo URL"),
    ("https://live.vimeo.com/76979871", "Unsupported URL"),
    ("https://www.dailymotion.com/playlist/x3ecp3", "Invalid Dailymotion URL"),
    ("https://www.dailymotion.com/someuser", "Invalid Dailymotion URL"),
    ("https://www.dailymotion.com/video/x5kesuj/playlist", "Invalid Dailymotion URL"),
    ("https://dai.ly/playlist/x3ecp3", "Invalid Dailymotion URL"),
    ("https://www.reddit.com/r/videos/", "Invalid Reddit URL"),
    ("https://www.reddit.com/user/someone", "Invalid Reddit URL"),
    ("https://www.reddit.com/r/videos/comments/6rrwyj/slug/abc123", "Invalid Reddit URL"),
    ("https://i.redd.it/abc123.jpg", "Unsupported URL"),
    ("https://x.com/SpaceX", "Invalid X URL"),
    ("https://x.com/i/spaces/1yNGaQLWpejGj", "Invalid X URL"),
    ("https://x.com/i/broadcasts/1yNGaQLWpejGj", "Invalid X URL"),
    ("https://t.co/abc123", "Unsupported URL"),
    ("https://www.twitch.tv/monstercat", "Invalid Twitch URL"),
    ("https://www.twitch.tv/monstercat/videos", "Invalid Twitch URL"),
    ("https://www.twitch.tv/collections/o9zZer3IQBhTJw", "Invalid Twitch URL"),
    ("https://clips.twitch.tv/embed?clip=abc", "Invalid Twitch URL"),
    ("https://player.twitch.tv/?channel=lotsofs", "Unsupported URL"),
)


class MediaUrlAcceptanceCorpusTests(unittest.TestCase):
    """The authoritative accept/reject decision for every supported grammar."""

    def test_accepts_every_valid_url(self) -> None:
        for platform, urls in VALID_BY_PLATFORM.items():
            for url in urls:
                with self.subTest(platform=platform, url=url):
                    self.assertEqual(detect_platform(url), platform)
                    self.assertEqual(validate_media_url(url), (True, ""))

    def test_rejects_every_invalid_url_with_its_message(self) -> None:
        for url, expected_fragment in INVALID_WITH_MESSAGE:
            with self.subTest(url=url):
                is_valid, error = validate_media_url(url)
                self.assertFalse(is_valid)
                self.assertIn(expected_fragment, error)


class MediaUrlCopyPasteNormalizationTests(unittest.TestCase):
    """Copy/paste damage (surrounding whitespace, HTML-escaped ``&``,
    zero-width characters) must not change the accept decision.
    """

    def test_accepts_url_with_surrounding_whitespace(self) -> None:
        self.assertEqual(
            validate_media_url("  https://www.youtube.com/watch?v=dQw4w9WgXcQ  "),
            (True, ""),
        )

    def test_accepts_url_with_html_escaped_ampersand(self) -> None:
        self.assertEqual(
            validate_media_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ&amp;list=PL0000000000"),
            (True, ""),
        )

    def test_accepts_url_with_zero_width_characters(self) -> None:
        self.assertEqual(
            validate_media_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ\u200b"),
            (True, ""),
        )


class NormalizeInfoUrlTests(unittest.TestCase):
    """Validated YouTube URLs reduce to ``watch?v=<id>``; anything else passes through."""

    CANONICAL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    def test_valid_forms_reduce_to_canonical_watch_url(self) -> None:
        for url in (
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=PL0000000000&start_radio=1",
            "https://youtu.be/dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ?si=abc",
            "https://www.youtube.com/shorts/dQw4w9WgXcQ?feature=share",
            "https://www.youtube.com/embed/dQw4w9WgXcQ",
            "https://www.youtube.com/v/dQw4w9WgXcQ",
            "  https://www.youtube.com/watch?v=dQw4w9WgXcQ&amp;list=PL0000000000  ",
        ):
            with self.subTest(url=url):
                self.assertEqual(normalize_info_url(url), self.CANONICAL)

    def test_non_youtube_urls_pass_through_unchanged(self) -> None:
        for url in (
            "https://www.tiktok.com/@user/video/7234567890123456789",
            "https://www.instagram.com/reel/Cabc123xyz/",
            "https://example.com/watch?v=dQw4w9WgXcQ",
        ):
            with self.subTest(url=url):
                self.assertEqual(normalize_info_url(url), url)

    def test_invalid_youtube_urls_pass_through_unchanged(self) -> None:
        for url in (
            "https://www.youtube.com/watch?v=tooshort",
            "https://www.youtube.com/shorts/dQw4w9WgXcQ/extra",
            "https://youtu.be/dQw4w9WgXcQ/extra",
            "https://www.youtube.com/watch",
            "https://www.youtube.com/playlist?list=PL0000000000",
        ):
            with self.subTest(url=url):
                self.assertEqual(normalize_info_url(url), url)


class YtDlpSourceRestrictionTests(unittest.TestCase):
    def test_no_platform_can_reach_the_generic_extractor(self) -> None:
        for platform in PLATFORMS:
            with self.subTest(platform=platform.id):
                self.assertTrue(platform.extractors)
                for pattern in platform.extractors:
                    for name in ("generic", "facebookredirecturl"):
                        self.assertIsNone(re.fullmatch(pattern, name, re.IGNORECASE))
                    self.assertNotIn(pattern.lstrip("-"), ("all", "default", ".*"))

    def test_forms_no_extractor_matches_are_rewritten(self) -> None:
        for url, expected in (
            ("https://www.youtu.be/dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
            ("https://m.tiktok.com/@u/photo/1234567890", "https://www.tiktok.com/@u/video/1234567890"),
            ("https://vm.tiktok.com/ZMabc123/", "https://vm.tiktok.com/ZMabc123/"),
            ("https://instagr.am/p/Cabcdef1234/", "https://www.instagram.com/p/Cabcdef1234/"),
        ):
            with self.subTest(url=url):
                args = source_args(url)
                self.assertEqual(args[-2:], ["--", expected])
                self.assertIn("--use-extractors", args)
                self.assertIn("--break-match-filters", args)


class CanonicalUrlTests(unittest.TestCase):
    def test_apple_episode_keeps_only_the_episode_parameter(self) -> None:
        url = "https://podcasts.apple.com/de/podcast/x/id1?l=en&i=2&uo=4"
        self.assertEqual(source_args(url)[-1], "https://podcasts.apple.com/de/podcast/x/id1?i=2")


class ShortLinkResolutionTests(unittest.TestCase):
    def _resolve(self, location: str) -> str:
        def client(**kwargs: object) -> httpx2.Client:
            redirect = httpx2.MockTransport(lambda _: httpx2.Response(302, headers={"location": location}))
            return real_client(transport=redirect)

        real_client = httpx2.Client
        with patch("app.utils.ytdlp.httpx2.Client", client):
            return source_args("https://on.soundcloud.com/abc123")[-1]

    def test_short_link_resolves_only_to_a_single_track(self) -> None:
        track = "https://soundcloud.com/forss/flickermood"
        self.assertEqual(self._resolve(track), track)
        for location in ("https://soundcloud.com/forss/sets/soulhack", "https://example.com/a/b"):
            with self.subTest(location=location):
                self.assertEqual(self._resolve(location), "https://on.soundcloud.com/abc123")


class FacebookResolutionTests(unittest.TestCase):
    URL = "https://fb.watch/abc123/"

    def _resolve(self, location: str) -> str:
        def handler(request: httpx2.Request) -> httpx2.Response:
            if request.url.host == "fb.watch":
                return httpx2.Response(302, headers={"location": location})
            return httpx2.Response(200)

        client = httpx2.Client(transport=httpx2.MockTransport(handler))
        with patch("app.utils.ytdlp.httpx2.Client", return_value=client):
            return source_args(self.URL)[-1]

    def test_target_is_followed_to_a_single_video(self) -> None:
        for target in (
            "https://www.facebook.com/watch/?v=1234567890",
            "https://www.facebook.com/watch/live/?v=1234567890",
            "https://www.facebook.com/page/videos/slug/1234567890/",
            "https://www.facebook.com/reel/1234567890",
        ):
            with self.subTest(target=target):
                self.assertEqual(self._resolve(target), target)

    def test_off_platform_and_invalid_targets_are_refused(self) -> None:
        for location in (
            "https://example.com/reel/1234567890",
            "https://evil.example\\.facebook.com/reel/1234567890",
            "https://www.facebook.com/groups/g/posts/1234567890",
        ):
            with self.subTest(location=location):
                self.assertEqual(self._resolve(location), self.URL)


class CanonicalVideoLinkTests(unittest.TestCase):
    def test_extractor_receives_the_single_video_form(self) -> None:
        cases = {
            "https://vimeo.com/76979871": "https://player.vimeo.com/video/76979871",
            "https://vimeo.com/160743502/abd0e13fb4": "https://player.vimeo.com/video/160743502?h=abd0e13fb4",
            "https://vimeo.com/160743502?h=abd0e13fb4": "https://player.vimeo.com/video/160743502?h=abd0e13fb4",
            "https://dai.ly/x5kesuj": "https://www.dailymotion.com/video/x5kesuj",
            "https://www.dailymotion.com/video/x5kesuj?playlist=x3ecp3": "https://www.dailymotion.com/video/x5kesuj",
            "https://redd.it/6rrwyj": "https://www.reddit.com/comments/6rrwyj",
            "https://old.reddit.com/comments/124pp33?x=1": "https://www.reddit.com/comments/124pp33",
            "https://twitter.com/a/status/12/photo/1?s=20": "https://x.com/a/status/12",
            "https://x.com/a/status/12/video/2": "https://x.com/a/status/12/video/2",
            "https://m.twitch.tv/videos/1536751224?t=1h": "https://www.twitch.tv/videos/1536751224",
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(source_args(url)[-1], expected)

    def test_multi_media_posts_are_limited_to_one_item(self) -> None:
        args = source_args("https://x.com/a/status/12")
        self.assertEqual(args[args.index("--playlist-items") + 1], "1")
        self.assertNotIn("--playlist-items", source_args("https://www.twitch.tv/videos/1"))


class RedditResolutionTests(unittest.TestCase):
    def _resolve(self, location: str) -> str:
        def handler(request: httpx2.Request) -> httpx2.Response:
            if request.url.host == "v.redd.it":
                return httpx2.Response(302, headers={"location": location})
            return httpx2.Response(200)

        client = httpx2.Client(transport=httpx2.MockTransport(handler))
        with patch("app.utils.ytdlp.httpx2.Client", return_value=client):
            return source_args("https://v.redd.it/zv89llsvexdz")[-1]

    def test_target_is_followed_only_to_a_reddit_post(self) -> None:
        post = "https://www.reddit.com/r/videos/comments/6rrwyj/slug/"
        self.assertEqual(self._resolve(post), post)
        for location in ("https://youtube.com/watch?v=dQw4w9WgXcQ", "https://www.reddit.com/r/videos/"):
            with self.subTest(location=location):
                self.assertEqual(self._resolve(location), "https://v.redd.it/zv89llsvexdz")


class HostnameCharacterTests(unittest.TestCase):
    def test_host_with_illegal_characters_has_no_platform(self) -> None:
        url = "https://evil.example\\.facebook.com/reel/1234567890"
        self.assertIsNone(detect_platform(url))
        self.assertFalse(validate_media_url(url)[0])


class LivestreamInfoTests(WebAppTestCase):
    def test_info_names_the_livestream_reason(self) -> None:
        with patch("app.routes.api.load_video_info_async", side_effect=LivestreamError):
            response = self.client.get("/api/info", params={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["reason"], "livestream")
        self.assertEqual(response.json()["message"], LIVESTREAM_MESSAGE)


class ClientRegistryTests(unittest.TestCase):
    def test_browser_module_matches_the_registry(self) -> None:
        module = Path(__file__).resolve().parents[1] / "app/static/js/platforms.js"
        self.assertEqual(module.read_text(encoding="utf-8"), render_client_module())


class DisabledPlatformTests(WebAppTestCase):
    """A platform switched off in Settings is refused on every URL-accepting path."""

    URL = "https://vimeo.com/76979871"

    def setUp(self) -> None:
        super().setUp()
        response = self._post_settings({"disabled_platforms": ["vimeo"]})
        self.assertEqual(response.status_code, 200, response.text)

    def _assert_refused(self, response) -> None:
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("Vimeo is disabled", response.json()["detail"])

    def test_dashboard_labels_the_url_field_and_reports_when_all_platforms_are_disabled(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn('for="urlInput">Media URL</label>', response.text)
        self.assertIn('placeholder="https://..."', response.text)
        self.assertNotIn("Supported platforms</summary>", response.text)

        response = self._post_settings({"disabled_platforms": [platform.id for platform in PLATFORMS]})
        self.assertEqual(response.status_code, 200)
        response = self.client.get("/")
        self.assertIn("All platforms are disabled in Settings", response.text)
        self.assertNotIn("Supported platforms</summary>", response.text)

    def test_info_thumbnail_submit_and_retry_are_refused(self) -> None:
        self._assert_refused(self.client.get("/api/info", params={"url": self.URL}))
        self._assert_refused(self.client.get("/api/thumbnail/resolve", params={"url": self.URL}))
        headers = {"X-CSRF-Token": self._csrf()}
        self._assert_refused(
            self.client.post("/api/submit", data={"url": self.URL, "type": "video", "quality": "max"}, headers=headers)
        )
        job_id = str(uuid.uuid4())
        db.insert_job(job_id, self.URL, "video", "max", "error")
        self._assert_refused(self.client.post(f"/api/jobs/{job_id}/retry", headers=headers))

    def test_queued_job_fails_at_pickup_without_downloading(self) -> None:
        job_id = str(uuid.uuid4())
        db.insert_job(job_id, self.URL, "video", "max", "processing")
        with patch.object(worker, "_download_media") as download:
            worker.process_job((job_id, self.URL, "video", "max"))
        download.assert_not_called()
        self.assertIn("Vimeo is disabled", db.get_job(job_id)["message"])

    def test_unknown_platform_id_is_rejected(self) -> None:
        self.assertEqual(self._post_settings({"disabled_platforms": ["nope"]}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
