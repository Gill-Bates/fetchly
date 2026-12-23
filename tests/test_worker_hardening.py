#!/usr/bin/env python3
#
# tests/test_worker_hardening.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Failure modes of the worker that are easy to hit and hard to see.

Each case here is one a job either dies from or leaks through: a title that
does not fit on disk, credentials quoted back in an error message, a worker
pool that starts a second time on top of itself.
"""

import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.utils import media_info
from app.workers import worker
from app.workers.worker import _redact_urls, sanitize_filename
from tests._support import WebAppTestCase


class SanitizeFilenameTests(unittest.TestCase):
    def test_plain_titles_pass_through(self):
        self.assertEqual(sanitize_filename("Harald Juhnke - Barfuss"), "Harald Juhnke - Barfuss")

    def test_path_and_reserved_characters_are_replaced(self):
        self.assertEqual(sanitize_filename("a/b:c*d"), "a_b_c_d")
        self.assertEqual(sanitize_filename("CON"), "video")
        self.assertEqual(sanitize_filename("   "), "video")

    def test_a_multibyte_title_stays_within_the_filesystem_limit(self):
        # 120 CJK characters are ~360 bytes; NAME_MAX is 255. Truncating by
        # character count alone made the whole job fail with ENAMETOOLONG.
        title = "あ" * 200
        cleaned = sanitize_filename(title)
        self.assertLessEqual(len(cleaned.encode("utf-8")), worker._STEM_MAX_BYTES)

    def test_the_budget_leaves_room_for_what_the_callers_append(self):
        stem = f"{sanitize_filename('あ' * 200)} ({worker._quality_label('max')})"
        # Worst case on the way to disk: the temp file of the finalize pass.
        longest = f"{stem}.finalized.webm".encode()
        self.assertLess(len(longest), 255)

    def test_ascii_titles_are_still_capped_by_character_count(self):
        self.assertEqual(len(sanitize_filename("a" * 300)), 120)


class RedactUrlsTests(unittest.TestCase):
    def test_signed_query_strings_are_dropped(self):
        tail = "ERROR: unable to download https://rr3.googlevideo.com/videoplayback?sig=SECRET&pot=TOKEN"
        redacted = _redact_urls(tail)
        self.assertNotIn("SECRET", redacted)
        self.assertNotIn("TOKEN", redacted)
        # The part that makes the error readable survives.
        self.assertIn("https://rr3.googlevideo.com/videoplayback?<redacted>", redacted)

    def test_urls_without_a_query_string_are_left_alone(self):
        tail = "ERROR: https://example.com/video.mp4 not found"
        self.assertEqual(_redact_urls(tail), tail)

    def test_text_without_urls_is_unchanged(self):
        self.assertEqual(_redact_urls("ffmpeg: no such file"), "ffmpeg: no such file")

    def test_command_debug_log_redacts_signed_url(self):
        with self.assertLogs(worker.logger, level="DEBUG") as captured:
            worker._run_cmd(
                [sys.executable, "-c", "pass", "https://example.com/media?token=secret"],
                timeout=3,
            )

        output = "\n".join(captured.output)
        self.assertIn("https://example.com/media?<redacted>", output)
        self.assertNotIn("secret", output)

    def test_command_failure_log_redacts_signed_url(self):
        command = [sys.executable, "-c", "pass", "https://example.com/media?token=secret"]
        with (
            self.assertLogs(worker.logger, level="ERROR") as captured,
            patch.object(worker.subprocess, "Popen", side_effect=OSError("spawn failed")),
            self.assertRaises(RuntimeError),
        ):
            worker._run_cmd(command, timeout=3)

        output = "\n".join(captured.output)
        self.assertIn("https://example.com/media?<redacted>", output)
        self.assertNotIn("secret", output)


class MediaTypeDerivationTests(unittest.TestCase):
    def test_audio_only_needs_every_stream_to_rule_out_video(self):
        audio = {"vcodec": "none", "acodec": "mp3"}
        storyboard = {"vcodec": "none", "acodec": "none"}
        unknown = {"vcodec": None, "acodec": None}
        self.assertEqual(media_info.derive_media_types([audio, storyboard]), ("audio",))
        self.assertEqual(media_info.derive_media_types([audio, unknown]), ("video", "audio"))
        self.assertIsNone(media_info.derive_media_types([storyboard]))


class YoutubeOutputLimitTests(unittest.TestCase):
    def test_stdout_limit_kills_process_while_draining_output(self):
        command = [sys.executable, "-c", "import os; exec('while True: os.write(1, b\\\"x\\\" * 4096)')"]
        with (
            patch.object(media_info, "_MAX_INFO_JSON_BYTES", 1024),
            subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc,
        ):
            stdout, _stderr, returncode, too_large = media_info._read_yt_dlp_output(proc)

        self.assertTrue(too_large)
        self.assertLessEqual(len(stdout), 1025)
        self.assertIsNotNone(returncode)


class WorkerLifecycleTests(unittest.TestCase):
    """stop_workers() must not hide threads that outlived the join."""

    def tearDown(self):
        with worker._worker_lock:
            worker._worker_threads.clear()
            worker._workers_started = False
        worker._shutdown_event.clear()

    def test_a_thread_that_survives_the_join_keeps_the_pool_marked_started(self):
        release = threading.Event()
        survivor = threading.Thread(target=release.wait, daemon=True)
        survivor.start()
        try:
            with worker._worker_lock:
                worker._worker_threads[:] = [survivor]
                worker._workers_started = True

            worker.stop_workers(timeout=0.0)

            # Still visible, so start_workers() takes its "already started"
            # early return instead of clearing the shutdown event and running a
            # second pool over the same job directories.
            self.assertIn(survivor, worker._worker_threads)
            self.assertTrue(worker._workers_started)
        finally:
            release.set()
            survivor.join(timeout=2)

    def test_threads_that_stopped_cleanly_are_forgotten(self):
        finished = threading.Thread(target=lambda: None, daemon=True)
        finished.start()
        finished.join(timeout=2)
        with worker._worker_lock:
            worker._worker_threads[:] = [finished]
            worker._workers_started = True

        worker.stop_workers(timeout=0.0)

        self.assertEqual(worker._worker_threads, [])
        self.assertFalse(worker._workers_started)


if __name__ == "__main__":
    unittest.main()


FB_URL = "https://www.facebook.com/share/v/1JwvpZAKbv/?mibextid=wwXIfr"
AUTH_ERRORS = (
    "ERROR: [facebook] 1JwvpZAKbv: Cannot parse data; please report this issue",
    "ERROR: [youtube] abc: Private video. Sign in if you've been granted access",
    "ERROR: [instagram] x: Login required. Use --cookies-from-browser or --cookies",
    "ERROR: [tiktok] x: This content isn't available, try again later",
    "ERROR: [facebook] x: You must be logged in to view this video",
)


class AuthRequiredErrorTests(unittest.TestCase):
    def _message(self, raw: str, cookie_path: Path) -> str:
        with patch.object(worker, "_resolve_cookie_file", return_value=cookie_path):
            return worker._user_facing_error(FB_URL, RuntimeError(f"yt-dlp failed with exit code 1: {raw}"))

    def test_private_or_login_gated_failures_point_to_the_cookie_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            for raw in AUTH_ERRORS:
                with self.subTest(raw=raw):
                    message = self._message(raw, Path(tmp) / "facebook_cookies.txt")
                    self.assertIn("requires authentication", message)
                    self.assertIn("Upload a cookie file", message)
                    self.assertIn("Settings", message)

    def test_unrelated_failures_stay_generic(self):
        with tempfile.TemporaryDirectory() as tmp:
            message = self._message("ERROR: HTTP Error 500", Path(tmp) / "facebook_cookies.txt")
        self.assertTrue(message.startswith("Job failed:"))


class InfoAuthFailureTests(WebAppTestCase):
    def _run_info(self, stderr: str):
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.communicate.return_value = ("", stderr)
        proc.returncode = 1
        with (
            patch.object(media_info.subprocess, "Popen", return_value=proc) as popen,
            patch.object(
                media_info,
                "_read_yt_dlp_output",
                return_value=(b"", stderr.encode(), 1, False),
            ),
            patch.object(media_info, "_cache_bucket", return_value=object()),
        ):
            return popen, self.client.get("/api/info", params={"url": FB_URL})

    def test_private_video_yields_a_clear_login_required_payload(self):
        media_info._cached_load_video_info.cache_clear()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("app.workers.worker._resolve_cookie_file", return_value=Path(tmp) / "facebook_cookies.txt"),
        ):
            popen, response = self._run_info(AUTH_ERRORS[0])
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["unavailable"])
        self.assertEqual(body["reason"], "login_required")
        self.assertIn("Upload a cookie file", body["message"])
        self.assertIs(body["private"], True)
        self.assertIs(body["cookies_configured"], False)
        # One bounded attempt on a non-YouTube platform: no retry loop.
        self.assertEqual(popen.call_count, 1)

    def test_configured_cookies_are_reported(self):
        media_info._cached_load_video_info.cache_clear()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("app.workers.worker._resolve_cookie_file", return_value=Path(tmp) / "facebook_cookies.txt"),
            patch("app.workers.worker.cookie_file_is_usable", return_value=True),
        ):
            _popen, response = self._run_info(AUTH_ERRORS[0])
        body = response.json()
        self.assertIs(body["cookies_configured"], True)
        self.assertIn("still denies access", body["message"])

    def test_the_loader_raises_only_after_the_last_client_failed(self):
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.communicate.return_value = ("", "Sign in to confirm you're not a bot")
        proc.returncode = 1
        with (
            patch.object(subprocess, "Popen", return_value=proc),
            patch.object(
                media_info,
                "_read_yt_dlp_output",
                return_value=(b"", b"Sign in to confirm you're not a bot", 1, False),
            ) as read_output,
            self.assertRaises(media_info.AuthRequiredError),
        ):
            media_info._load_video_info_uncached("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(read_output.call_count, 2)


class AuthRequiredClassifierTests(unittest.TestCase):
    def test_representative_auth_errors_are_classified(self):
        for raw in (*AUTH_ERRORS, "ERROR: [youtube] x: Sign in to confirm you're not a bot"):
            with self.subTest(raw=raw):
                self.assertTrue(media_info.is_auth_required_error(raw))

    def test_network_and_generic_errors_are_not_classified(self):
        for raw in (
            "ERROR: HTTP Error 500",
            "ERROR: Unable to download webpage: timed out",
            "ERROR: [youtube] x: Video unavailable",
            "",
        ):
            with self.subTest(raw=raw):
                self.assertFalse(media_info.is_auth_required_error(raw))


class DownloadSettingsReadOnceTests(unittest.TestCase):
    def test_a_max_quality_job_uses_one_settings_read_for_command_and_finalization(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "job").mkdir()
            (base / "job" / "stem.mp4").write_bytes(b"x")
            reads = iter([(4, "source"), (9, "universal")])
            build = MagicMock(return_value=["yt-dlp"])
            finalize = MagicMock(return_value=base / "job" / "stem.mp4")
            with (
                patch.object(worker, "_get_base_dir", return_value=base),
                patch.object(worker, "_check_job_alive"),
                patch.object(worker, "_check_cancellation"),
                patch.object(worker, "normalize_info_url", side_effect=lambda u: u),
                patch.object(worker, "_build_output_stem", return_value="stem"),
                patch.object(worker, "_download_tuning", side_effect=lambda: next(reads)),
                patch.object(worker, "_download_runtime_limits", return_value=MagicMock(transcode_timeout_seconds=1)),
                patch.object(worker, "_transition_worker_status_or_abort"),
                patch.object(worker, "_run_ytdlp_download"),
                patch.object(worker, "_rename_thumbnail"),
                patch.object(worker, "_build_ytdlp_cmd", build),
                patch.object(worker, "_finalize_video_download", finalize),
            ):
                worker._download_media("job", "https://example.com/v", quality="max", media_type="video")
        self.assertEqual(build.call_args.kwargs["output_mode"], "source")
        self.assertEqual(build.call_args.kwargs["concurrent_fragments"], 4)
        self.assertEqual(finalize.call_args.kwargs["output_mode"], "source")


class FindAudioSourceTests(unittest.TestCase):
    def _find(self, *names: str, dirs: tuple[str, ...] = ()) -> str | None:
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp)
            for name in names:
                (job_dir / name).write_bytes(b"x")
            for name in dirs:
                (job_dir / name).mkdir()
            found = worker._find_audio_source(job_dir, "stem")
            return None if found is None else found.name

    def test_an_upper_case_extension_is_found(self):
        self.assertEqual(self._find(f"stem{worker.SOURCE_MARKER}.M4A"), f"stem{worker.SOURCE_MARKER}.M4A")

    def test_a_directory_with_an_audio_extension_is_not_a_source(self):
        self.assertIsNone(self._find(dirs=(f"stem{worker.SOURCE_MARKER}.m4a", f"stem{worker.SOURCE_MARKER}.OPUS")))

    def test_partial_files_are_ignored(self):
        self.assertIsNone(self._find(f"stem{worker.SOURCE_MARKER}.m4a.part", f"stem{worker.SOURCE_MARKER}.ytdl"))

    def test_several_candidates_resolve_to_the_same_file(self):
        names = (f"stem{worker.SOURCE_MARKER}.opus", f"stem{worker.SOURCE_MARKER}.m4a")
        self.assertEqual(self._find(*names), self._find(*reversed(names)))


class AnalysisDurationFallbackTests(unittest.TestCase):
    def _submitted_duration(self, probed: float | None, stored: float | None) -> float | None:
        job = ("j", "https://example.com/v", "audio", "max")
        with (
            patch.object(worker, "_check_job_alive"),
            patch.object(worker, "_download_media", return_value=Path("/tmp/a.m4a")),
            patch.object(worker, "_get_filesize", return_value=1),
            patch.object(worker, "_probe_media", return_value=("aac", 128, probed)),
            patch.object(worker, "_title_from_output_name", return_value="t"),
            patch.object(worker, "_transition_if_processing", return_value=True),
            patch.object(worker, "get_job", return_value={"duration_seconds": stored}),
            patch.object(worker, "submit_analysis") as submit,
        ):
            worker.process_job(job)
        return submit.call_args.kwargs["duration_seconds"]

    def test_a_failed_probe_falls_back_to_the_stored_duration(self):
        self.assertEqual(self._submitted_duration(None, 3600.0), 3600.0)

    def test_a_probe_measurement_keeps_precedence(self):
        self.assertEqual(self._submitted_duration(200.0, 3600.0), 200.0)

    def test_without_any_duration_nothing_is_passed(self):
        self.assertIsNone(self._submitted_duration(None, None))
