#!/usr/bin/env python3
#
# tests/test_duration.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import json
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.routes.trim import _duration_validation_error
from app.utils import db
from app.utils.duration import format_seconds, round_seconds
from app.workers.worker import _probe_media


class DurationRoundingTests(unittest.TestCase):
    def test_rounds_finite_numeric_values_to_one_decimal(self) -> None:
        self.assertEqual(round_seconds(213.44), 213.4)
        self.assertEqual(round_seconds(213.46), 213.5)
        self.assertEqual(round_seconds(213), 213.0)

    def test_rejects_non_numeric_and_non_finite_values(self) -> None:
        for value in (None, True, "213.4", float("nan"), float("inf")):
            with self.subTest(value=value):
                self.assertIsNone(round_seconds(value))

    def test_formats_whole_and_fractional_seconds(self) -> None:
        self.assertEqual(format_seconds(213.0), "213")
        self.assertEqual(format_seconds(213.44), "213.4")


class DurationPipelineTests(unittest.TestCase):
    def test_probe_preserves_one_decimal_duration(self) -> None:
        payload = json.dumps(
            {
                "format": {"duration": "213.44", "bit_rate": "128000"},
                "streams": [{"codec_type": "audio", "codec_name": "opus"}],
            }
        )
        with patch("app.workers.worker._run_cmd", return_value=payload):
            codec, bitrate_kbps, duration_seconds = _probe_media(Path("track.opus"), "audio")

        self.assertEqual(codec, "opus")
        self.assertEqual(bitrate_kbps, 128)
        self.assertEqual(duration_seconds, 213.4)

    def test_trim_duration_guard_accepts_the_rounded_track_end(self) -> None:
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT 213.4 AS duration_seconds").fetchone()
        self.assertIsNotNone(row)

        # sqlite3.Row membership checks values, not column names. The route
        # therefore passes the value directly to the shared duration guard.
        self.assertNotIn("duration_seconds", row)
        self.assertIsNone(_duration_validation_error(213.4, row["duration_seconds"]))

        error = _duration_validation_error(213.5, row["duration_seconds"])
        self.assertIsNotNone(error)
        self.assertEqual(error.status_code, 400)
        self.assertIn(b"213.4s", error.body)

    def test_stats_round_aggregated_minutes_to_one_decimal(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "jobs.db"
            with patch.object(db, "DB_PATH", db_path):
                db.init_db()
                with sqlite3.connect(db_path) as connection:
                    connection.execute(
                        """
                        INSERT INTO jobs (
                            id, url, type, status, finished_at, duration_seconds, lalal_split_done
                        ) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, ?, ?)
                        """,
                        ("audio-job", "https://example.com/audio", "audio", "done", 213.4, 1),
                    )
                    connection.execute(
                        """
                        INSERT INTO jobs (id, url, type, status, finished_at, duration_seconds)
                        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP, ?)
                        """,
                        ("video-job", "https://example.com/video", "video", "done", 213.4),
                    )
                    connection.commit()

                    stored_type = connection.execute(
                        "SELECT typeof(duration_seconds) FROM jobs WHERE id='audio-job'"
                    ).fetchone()[0]

                stats = db.get_stats()

        self.assertEqual(stored_type, "real")
        self.assertEqual(stats["total_minutes"], 7.1)
        self.assertEqual(stats["total_lalal_minutes"], 3.6)


class TrimRequestBoundsTests(unittest.TestCase):
    def test_huge_finite_times_are_rejected_before_millisecond_rounding(self) -> None:
        from pydantic import ValidationError

        from app.routes.trim import TrimRequest

        for payload in ({"start": 0, "end": 1e308}, {"start": 1e308, "end": 1e308}):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                TrimRequest(**payload)

        self.assertEqual(TrimRequest(start=1, end=30.5).end, 30.5)


class TrimRouteTests(unittest.TestCase):
    def _trim_status(self, start: float, end: float) -> int:
        """400 when the selection is rejected, 404 once it passed (the job is unknown)."""
        import asyncio

        from app.routes import trim

        with (
            patch.object(trim, "_resolve_job_path", lambda name: Path(name or "")),
            patch.object(trim, "get_job", return_value=None),
        ):
            response = asyncio.run(trim.trim_audio(uuid.uuid4(), trim.TrimRequest(start=start, end=end), _user="admin"))
        return response.status_code

    def test_selection_length_is_judged_in_whole_milliseconds(self) -> None:
        for start_ms, end_ms, expected in (
            (0, 999, 400),
            (0, 1000, 404),
            (1, 1001, 404),
            (424005, 1024005, 404),
            (0, 599999, 404),
            (0, 600000, 404),
            (0, 600001, 400),
            (1, 600001, 404),
            (1, 600002, 400),
        ):
            with self.subTest(start_ms=start_ms, end_ms=end_ms):
                self.assertEqual(self._trim_status(start_ms / 1000, end_ms / 1000), expected)

    def _delete(self, files: list[str], **query: str | None) -> tuple[object, list[str]]:
        import asyncio

        from fastapi import HTTPException

        from app.routes import trim

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in files:
                (root / name).write_bytes(b"x")
            if "directory" in query:
                (root / "trim_9_9.wav").mkdir()
            with (
                patch.object(trim, "_resolve_job_path", lambda name: Path(name or "")),
                patch.object(trim, "job_dir", return_value=root),
            ):
                try:
                    result: object = asyncio.run(
                        trim.delete_trim(uuid.uuid4(), trim_id=query.get("trim_id"), _user="admin")
                    )
                except HTTPException as exc:
                    result = exc
            return result, sorted(p.name for p in root.iterdir())

    def test_delete_validates_every_supplied_trim_id(self) -> None:
        from fastapi import HTTPException

        files = ["trim_1_1001.wav", "trim_2_2002.wav"]
        for bad in ("", "x", "1_", "1_2\n"):
            with self.subTest(trim_id=bad):
                result, remaining = self._delete(files, trim_id=bad)
                self.assertIsInstance(result, HTTPException)
                self.assertEqual(getattr(result, "status_code", None), 400)
                self.assertEqual(remaining, files)

    def test_delete_removes_one_trim_or_all_when_the_parameter_is_missing(self) -> None:
        files = ["trim_1_1001.wav", "trim_2_2002.wav"]
        result, remaining = self._delete(files, trim_id="1_1001")
        self.assertEqual(result, {"ok": True, "deleted": 1})
        self.assertEqual(remaining, ["trim_2_2002.wav"])

        result, remaining = self._delete(files)
        self.assertEqual(result, {"ok": True, "deleted": 2})
        self.assertEqual(remaining, [])

    def test_delete_all_leaves_stem_intermediates_temp_files_and_other_names(self) -> None:
        keep = [
            "trim_1_1001_vocals.wav",
            "trim_1_1001_instrumental.wav",
            "trim_1_1001.lalalsrc.ab12cd34.wav",
            "trim_abc.wav",
            "trim_1_1001.wav.tmp",
            "trim_1_1001_vocals.mp3",
        ]
        result, remaining = self._delete(["trim_1_1001.wav", *keep])
        self.assertEqual(result, {"ok": True, "deleted": 1})
        self.assertEqual(remaining, sorted(keep))

    def test_delete_all_skips_a_directory_named_like_a_trim(self) -> None:
        result, remaining = self._delete(["trim_1_1001.wav"], directory="yes")
        self.assertEqual(result, {"ok": True, "deleted": 1})
        self.assertEqual(remaining, ["trim_9_9.wav"])

    def test_a_vanished_ffmpeg_does_not_mask_the_timeout_response(self) -> None:
        import asyncio
        import json

        from app.routes import trim

        class VanishedProcess:
            returncode = None

            def __init__(self) -> None:
                self.stderr = asyncio.StreamReader()
                self.stderr.feed_eof()
                self.calls = 0

            def kill(self) -> None:
                raise ProcessLookupError

            async def wait(self) -> int:
                self.calls += 1
                if self.calls == 1:
                    raise TimeoutError
                return 0

        job = {"type": "audio", "status": "done", "duration_seconds": 100, "filename": "song.mp3"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "song.mp3"
            source.write_bytes(b"x")
            with (
                patch.object(trim, "_resolve_job_path", lambda _name: source),
                patch.object(trim, "get_job", return_value=job),
                patch.object(trim, "job_dir", return_value=root),
                patch.object(trim, "governor", SimpleNamespace(transcode_semaphore=asyncio.Semaphore(1))),
                patch(
                    "asyncio.create_subprocess_exec", AsyncMock(side_effect=lambda *_args, **_kwargs: VanishedProcess())
                ),
            ):
                response = asyncio.run(trim.trim_audio(uuid.uuid4(), trim.TrimRequest(start=0, end=10), _user="admin"))
        self.assertEqual(response.status_code, 500)
        self.assertEqual(json.loads(response.body), {"error": "Trim operation timed out"})

    def test_empty_trim_is_not_cached_or_published(self) -> None:
        import asyncio

        from app.routes import trim

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "song.mp3"
            source.write_bytes(b"source")
            cached = root / "trim_0_10000.wav"
            cached.touch()

            async def spawn(*cmd, **_kwargs):
                Path(cmd[-1]).touch()
                reader = asyncio.StreamReader()
                reader.feed_eof()
                return SimpleNamespace(returncode=0, stderr=reader, wait=AsyncMock(return_value=0))

            with (
                patch.object(trim, "_resolve_job_path", lambda _name: source),
                patch.object(
                    trim,
                    "get_job",
                    return_value={"type": "audio", "status": "done", "duration_seconds": 100, "filename": "song.mp3"},
                ),
                patch.object(trim, "job_dir", return_value=root),
                patch.object(trim, "governor", SimpleNamespace(transcode_semaphore=asyncio.Semaphore(1))),
                patch.object(trim.asyncio, "create_subprocess_exec", side_effect=spawn) as create,
            ):
                response = asyncio.run(trim.trim_audio(uuid.uuid4(), trim.TrimRequest(start=0, end=10), _user="admin"))
            self.assertEqual(response.status_code, 500)
            self.assertEqual(json.loads(response.body), {"error": "Trim operation produced no audio"})
            self.assertEqual(create.call_count, 1)
            self.assertEqual(cached.stat().st_size, 0)
            self.assertFalse(list(root.glob("*.tmp")))

    def test_repeated_cancellation_reaps_trim_before_removing_the_temp_file(self) -> None:
        import asyncio

        from app.routes import trim

        async def scenario(root: Path, source: Path) -> None:
            started = asyncio.Event()
            reaping = asyncio.Event()
            finish = asyncio.Event()
            reaped = asyncio.Event()
            temp_path = None

            class Process:
                returncode = None

                def __init__(self) -> None:
                    self.stderr = asyncio.StreamReader()
                    self.stderr.feed_eof()
                    self.calls = 0

                def kill(self) -> None:
                    pass

                async def wait(self) -> int:
                    self.calls += 1
                    if self.calls == 1:
                        started.set()
                        await asyncio.Event().wait()
                    reaping.set()
                    await finish.wait()
                    reaped.set()
                    self.returncode = -9
                    return -9

            async def spawn(*cmd, **_kwargs):
                nonlocal temp_path
                temp_path = Path(cmd[-1])
                temp_path.write_bytes(b"unfinished")
                return Process()

            with (
                patch.object(trim, "_resolve_job_path", lambda _name: source),
                patch.object(
                    trim,
                    "get_job",
                    return_value={"type": "audio", "status": "done", "duration_seconds": 100, "filename": "song.mp3"},
                ),
                patch.object(trim, "job_dir", return_value=root),
                patch.object(trim, "governor", SimpleNamespace(transcode_semaphore=asyncio.Semaphore(1))),
                patch.object(trim.asyncio, "create_subprocess_exec", side_effect=spawn),
            ):
                task = asyncio.create_task(
                    trim.trim_audio(uuid.uuid4(), trim.TrimRequest(start=0, end=10), _user="admin")
                )
                try:
                    await asyncio.wait_for(started.wait(), 1.0)
                    task.cancel()
                    await asyncio.wait_for(reaping.wait(), 1.0)
                    task.cancel()
                    await asyncio.sleep(0)
                    self.assertFalse(task.done())
                    self.assertTrue(temp_path is not None and temp_path.exists())
                finally:
                    finish.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(task, 1.0)
            self.assertTrue(reaped.is_set())
            self.assertFalse(list(root.glob("*.tmp")))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "song.mp3"
            source.write_bytes(b"source")
            asyncio.run(scenario(root, source))


class StatsCacheClockTests(unittest.TestCase):
    def test_cache_ttl_follows_the_monotonic_clock(self) -> None:
        import asyncio

        from app.routes import api

        calls = []
        clock = [100.0]

        def fake_stats() -> dict[str, int]:
            calls.append(1)
            return {"jobs": len(calls)}

        api._invalidate_stats_cache()
        self.addCleanup(api._invalidate_stats_cache)
        with patch.object(api, "get_stats", fake_stats), patch.object(api, "monotonic", lambda: clock[0]):
            first = asyncio.run(api.get_cached_stats())
            clock[0] = 130.0
            second = asyncio.run(api.get_cached_stats())
            clock[0] = 100.0 + api._STATS_CACHE_TTL_SECONDS + 1
            third = asyncio.run(api.get_cached_stats())

        self.assertEqual((first, second, third), ({"jobs": 1}, {"jobs": 1}, {"jobs": 2}))


if __name__ == "__main__":
    unittest.main()
