#!/usr/bin/env python3
#
# tests/test_lalal_route_safety.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import asyncio
import tempfile
import unittest
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx2
from fastapi import HTTPException
from gillbates_lalal_ai import LalalError, LalalUnavailableError

from app.integrations.lalal.policy import max_result_download_bytes
from app.routes import lalal, media


class LalalRouteSafetyTests(unittest.TestCase):
    def test_ffmpeg_runners_retain_only_the_stderr_tail_and_reject_unknown_exit(self) -> None:
        async def check() -> None:
            for returncode in (0, None):
                for runner in (lalal._run_ffmpeg, media._run_mp3_ffmpeg):
                    stderr = asyncio.StreamReader()
                    payload = b"start" + b"x" * 20000 + b"end"
                    stderr.feed_data(payload)
                    stderr.feed_eof()
                    proc = AsyncMock(stderr=stderr, returncode=returncode)
                    with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=proc)):
                        if runner is lalal._run_ffmpeg:
                            if returncode is None:
                                with self.assertRaisesRegex(RuntimeError, "failed"):
                                    await runner(["ffmpeg"], description="decode")
                            else:
                                await runner(["ffmpeg"], description="decode")
                        else:
                            code, tail = await runner(["ffmpeg"])
                            self.assertEqual(code, 0 if returncode == 0 else -1)
                            self.assertEqual(tail, payload[-4096:])

        asyncio.run(check())

    def test_repeated_cancellation_waits_for_ffmpeg_reaping_and_reader_cleanup(self) -> None:
        async def check(runner) -> None:
            running, reaping, release, reader_closed = (asyncio.Event() for _ in range(4))

            class Stderr:
                async def read(self, _size):
                    try:
                        await asyncio.Future()
                    finally:
                        reader_closed.set()

            class Process:
                returncode = None
                stderr = Stderr()
                waits = 0

                def kill(self):
                    pass

                async def wait(self):
                    self.waits += 1
                    if self.waits == 1:
                        running.set()
                        await asyncio.Future()
                    reaping.set()
                    await release.wait()
                    self.returncode = -9
                    return -9

            with patch("asyncio.create_subprocess_exec", AsyncMock(return_value=Process())):
                kwargs = {"description": "decode"} if runner is lalal._run_ffmpeg else {}
                task = asyncio.create_task(runner(["ffmpeg"], **kwargs))
                try:
                    async with asyncio.timeout(2):
                        await running.wait()
                        task.cancel()
                        await reaping.wait()
                        task.cancel()
                        barrier = asyncio.get_running_loop().create_future()
                        asyncio.get_running_loop().call_soon(barrier.set_result, None)
                        await barrier
                        self.assertFalse(task.done())
                        release.set()
                        with self.assertRaises(asyncio.CancelledError):
                            await task
                        self.assertTrue(reader_closed.is_set())
                finally:
                    release.set()
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

        for runner in (lalal._run_ffmpeg, media._run_mp3_ffmpeg):
            with self.subTest(runner=runner.__name__):
                asyncio.run(check(runner))

    def test_capacity_exhaustion_returns_retryable_error(self) -> None:
        async def check() -> HTTPException:
            original_capacity = lalal._processing_capacity
            try:
                lalal._processing_capacity = asyncio.Semaphore(0)
                with patch.object(lalal, "_LALAL_CAPACITY_WAIT_SECONDS", 0.01):
                    with self.assertRaises(HTTPException) as raised:
                        async with lalal._processing_capacity_slot():
                            self.fail("unreachable")
                return raised.exception
            finally:
                lalal._processing_capacity = original_capacity

        error = asyncio.run(check())
        self.assertEqual(error.status_code, 503)
        self.assertEqual(error.headers, {"Retry-After": "5"})

    def test_capacity_slot_is_released_after_processing(self) -> None:
        async def check() -> None:
            original_capacity = lalal._processing_capacity
            try:
                capacity = asyncio.Semaphore(1)
                lalal._processing_capacity = capacity
                async with lalal._processing_capacity_slot():
                    self.assertTrue(capacity.locked())
                self.assertFalse(capacity.locked())
            finally:
                lalal._processing_capacity = original_capacity

        asyncio.run(check())

    def test_processing_attempt_cleans_outputs_before_releasing_lock(self) -> None:
        async def check(lock_file: Path, output_path: Path) -> None:
            with self.assertRaisesRegex(RuntimeError, "split failed"):
                async with lalal._processing_attempt(lock_file, output_path):
                    raise RuntimeError("split failed")
            self.assertFalse(output_path.exists())

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            output_path = root / "vocals.mp3"
            output_path.write_bytes(b"partial")
            asyncio.run(check(root / ".lalal.lock", output_path))

    def test_mp3_stem_is_published_by_atomic_rename(self) -> None:
        async def check(source: Path, target: Path) -> None:
            await lalal._finalize_stem(source, target)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "returned.mp3"
            target = root / "vocals.mp3"
            source.write_bytes(b"complete stem")

            asyncio.run(check(source, target))

            self.assertFalse(source.exists())
            self.assertEqual(target.read_bytes(), b"complete stem")


class LalalTrimSelectionTests(unittest.TestCase):
    """Without a trim_id exactly one regular match is accepted; the callers keep their own errors."""

    def _input(self, names: list[str], *, directories: tuple[str, ...] = ()) -> tuple[str, str | int]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in names:
                (root / name).write_bytes(b"x")
            for name in directories:
                (root / name).mkdir()
            (root / "trim_5_6.wav").symlink_to(root / "missing.wav")
            try:
                path, trim_id = asyncio.run(lalal._latest_trim_input(root, None))
            except HTTPException as exc:
                return "error", exc.status_code
            return path.name, trim_id

    def test_input_selection_accepts_exactly_one_regular_trim(self) -> None:
        self.assertEqual(self._input([]), ("error", 400))
        self.assertEqual(self._input(["trim_1_1001.wav"]), ("trim_1_1001.wav", "1_1001"))
        self.assertEqual(self._input(["trim_1_1001.wav", "trim_2_2002.wav"]), ("error", 400))
        self.assertEqual(self._input([], directories=("trim_3_4.wav",)), ("error", 400))

    def test_input_selection_ignores_stem_intermediates(self) -> None:
        names = ["trim_1_1001.wav", "trim_1_1001_vocals.wav", "trim_1_1001_instrumental.wav"]
        self.assertEqual(self._input(names), ("trim_1_1001.wav", "1_1001"))

    def test_input_that_vanishes_after_selection_is_reported_as_gone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "trim_1_1001.wav").write_bytes(b"x")
            with patch.object(lalal, "path_is_file", AsyncMock(return_value=False)):
                with self.assertRaises(HTTPException) as raised:
                    asyncio.run(lalal._latest_trim_input(root, None))
        self.assertEqual(raised.exception.status_code, 404)

    def _result(self, names: list[str], *, directories: tuple[str, ...] = ()) -> tuple[str, str | int]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in names:
                (root / name).write_bytes(b"x")
            for name in directories:
                (root / name).mkdir()
            (root / "trim_5_6_vocals.mp3").symlink_to(root / "missing.mp3")
            try:
                path, base_name = asyncio.run(lalal._latest_trim_result(root, "vocals", None))
            except HTTPException as exc:
                return "error", exc.status_code
            return path.name, base_name

    def test_result_selection_accepts_exactly_one_regular_stem(self) -> None:
        self.assertEqual(self._result([]), ("error", 404))
        self.assertEqual(self._result(["trim_1_1001_vocals.mp3"]), ("trim_1_1001_vocals.mp3", "trim_1_1001"))
        self.assertEqual(self._result(["trim_1_1_vocals.mp3", "trim_2_2_vocals.mp3"]), ("error", 400))
        self.assertEqual(self._result([], directories=("trim_3_4_vocals.mp3",)), ("error", 404))


class LalalCredentialValidationTests(unittest.TestCase):
    def _activate(self, error: BaseException) -> HTTPException:
        body = lalal.ActivationKeyRequest(email="a@example.com", activation_key="key")
        with patch("gillbates_lalal_ai.LalalClient.check_quota", AsyncMock(side_effect=error)):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(lalal.api_lalal_auth_activation_key(body, _user="admin"))
        return raised.exception

    def test_transient_errors_never_report_an_invalid_key(self) -> None:
        for error in (LalalUnavailableError("HTTP 429"), httpx2.ConnectError("down")):
            with self.subTest(error=type(error).__name__):
                self.assertEqual(self._activate(error).status_code, 503)

    def test_rejected_key_and_timeout_keep_their_status(self) -> None:
        self.assertEqual(self._activate(LalalError("Invalid API key")).status_code, 400)
        self.assertEqual(self._activate(TimeoutError()).status_code, 504)

    def test_status_keeps_the_last_verdict_on_a_transient_error(self) -> None:
        settings = {
            "lalalaai_email": "a@example.com",
            "lalalaai_auth_key": "key",
            "lalalaai_auth_checked_at": 0,
            "lalalaai_auth_is_valid": True,
            "lalalaai_minutes_left": 12,
        }
        for error, expected_valid in (
            (LalalUnavailableError("HTTP 503"), True),
            (LalalError("Invalid API key"), False),
        ):
            with (
                self.subTest(error=str(error)),
                patch.object(lalal, "get_settings", return_value=settings),
                patch.object(lalal, "_commit_auth_settings", AsyncMock(return_value=True)),
                patch("gillbates_lalal_ai.LalalClient.check_quota", AsyncMock(side_effect=error)),
            ):
                result = asyncio.run(lalal.api_lalal_status(force_refresh=True, _user="admin"))
                self.assertEqual(result.token_valid, expected_valid)


class LalalQuotaInvalidationTests(unittest.TestCase):
    def test_a_status_call_in_flight_cannot_restore_the_balance_a_split_expired(self) -> None:
        settings = {
            "lalalaai_email": "a@example.com",
            "lalalaai_auth_key": "key",
            "lalalaai_auth_checked_at": 0,
            "lalalaai_auth_is_valid": True,
            "lalalaai_minutes_left": 12,
        }
        stored: list[dict[str, object]] = []

        async def scenario() -> None:
            started, release = asyncio.Event(), asyncio.Event()

            async def slow_quota(*_args: object, **_kwargs: object) -> dict[str, object]:
                started.set()
                await release.wait()
                return {"minutes_left": 40}

            with (
                patch.object(lalal, "get_settings", return_value=settings),
                patch.object(lalal, "set_settings", side_effect=stored.append),
                patch("gillbates_lalal_ai.LalalClient.check_quota", slow_quota),
                patch("gillbates_lalal_ai.parse_minutes_left", return_value=40.0),
            ):
                status = asyncio.create_task(lalal.api_lalal_status(force_refresh=True, _user="admin"))
                await started.wait()
                await lalal._invalidate_auth_validation_cache()
                release.set()
                await status

        asyncio.run(scenario())
        self.assertEqual(stored, [{"lalalaai_auth_checked_at": 0}])


class LalalDurationGuardTests(unittest.TestCase):
    def _split(self, duration: object, *, guard: bool) -> str:
        """Return "blocked" on the guard's 400, "passed" once the route moved on."""
        job = {"status": "done", "type": "audio", "filename": "song.mp3", "bpm": None, "duration_seconds": duration}
        settings = {"lalalaai_auth_key": "key", "lalalaai_duration_guard": guard}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "song.mp3"
            source.write_bytes(b"x")
            with (
                patch.object(lalal, "_require_initialized"),
                patch.object(lalal, "get_job", return_value=job),
                patch.object(lalal, "job_dir", return_value=Path(tmp)),
                patch.object(lalal, "resolve_job_path", return_value=source),
                patch.object(lalal, "get_settings", return_value=settings),
                patch.object(lalal, "_get_cached_split_response", AsyncMock(return_value=None)),
                patch.object(lalal, "_queue_event", None),
            ):
                try:
                    asyncio.run(lalal.lalal_split(uuid.uuid4(), _user="admin"))
                except HTTPException as exc:
                    self.assertEqual(exc.status_code, 400)
                    return "blocked"
                except RuntimeError:
                    # First statement after the guard: the route is not wired up in this test.
                    return "passed"
        raise AssertionError("route returned without reaching either outcome")

    def test_guard_on_blocks_only_tracks_over_the_limit(self) -> None:
        for duration, outcome in ((599, "passed"), (600, "passed"), (601, "blocked")):
            with self.subTest(duration=duration):
                self.assertEqual(self._split(duration, guard=True), outcome)

    def test_guard_on_blocks_unknown_or_invalid_duration(self) -> None:
        for duration in (None, "n/a", float("nan"), True):
            with self.subTest(duration=duration):
                self.assertEqual(self._split(duration, guard=True), "blocked")

    def test_guard_off_lets_long_and_unknown_tracks_through(self) -> None:
        for duration in (601, 5000, None):
            with self.subTest(duration=duration):
                self.assertEqual(self._split(duration, guard=False), "passed")


class LalalFinalizeCleanupTests(unittest.TestCase):
    """A failing transcode after process_file must not strand WAV intermediates."""

    client_kwargs: dict[str, object] = {}

    def _run(
        self, fail_on: str | None, error: BaseException, suffix: str = ".wav"
    ) -> tuple[list[str], BaseException | None]:
        """Run the route with `fail_on` ("stem"/"backing") failing; return (leftover names, raised)."""
        job = {"status": "done", "type": "audio", "filename": "song.mp3", "bpm": None, "duration_seconds": 100}
        settings = {"lalalaai_auth_key": "key", "lalalaai_duration_guard": True}

        class FakeClient:
            def __init__(self, _key: str, **kwargs: object) -> None:
                LalalFinalizeCleanupTests.client_kwargs = kwargs

            async def __aenter__(self) -> FakeClient:
                return self

            async def __aexit__(self, *_exc: object) -> None:
                return None

            async def process_file(self, _src: Path, output_dir: Path, **_kwargs: object) -> dict[str, Path]:
                stem, backing = output_dir / f"song_vocals{suffix}", output_dir / f"song_backing{suffix}"
                stem.write_bytes(b"s")
                backing.write_bytes(b"b")
                return {"stem": stem, "backing": backing}

        async def fake_transcode(source: Path, target: Path) -> None:
            if fail_on is not None and source.name == f"song_{'vocals' if fail_on == 'stem' else 'backing'}{suffix}":
                raise error
            target.write_bytes(b"mp3")

        @asynccontextmanager
        async def slot() -> AsyncIterator[None]:
            yield

        raised: BaseException | None = None
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "song.mp3"
            source.write_bytes(b"x")
            (root / "other_vocals.mp3").write_bytes(b"cached")
            with (
                patch.object(lalal, "_require_initialized"),
                patch.object(lalal, "get_job", return_value=job),
                patch.object(lalal, "job_dir", return_value=root),
                patch.object(lalal, "resolve_job_path", return_value=source),
                patch.object(lalal, "get_settings", return_value=settings),
                patch.object(lalal, "_get_cached_split_response", AsyncMock(return_value=None)),
                patch.object(lalal, "_queue_event", lambda _payload: None),
                patch.object(lalal, "_processing_capacity_slot", slot),
                patch.object(lalal, "_decode_for_upload", AsyncMock(return_value=(source, None))),
                patch.object(lalal, "transcode_to_mp3", fake_transcode),
                patch.object(lalal, "update_job"),
                patch.object(lalal, "_invalidate_auth_validation_cache", AsyncMock()),
                patch("gillbates_lalal_ai.LalalClient", FakeClient),
            ):
                try:
                    asyncio.run(lalal.lalal_split(uuid.uuid4(), _user="admin"))
                except BaseException as exc:  # noqa: BLE001 - the exception type is the assertion
                    raised = exc
            leftovers = sorted(p.name for p in root.iterdir() if not p.name.endswith(".lock"))
        return leftovers, raised

    def test_client_gets_the_persisted_result_size_limit_as_a_callable(self) -> None:
        self._run(None, RuntimeError("unused"))
        self.assertIs(self.client_kwargs["max_download_bytes"], max_result_download_bytes)

    def test_successful_wav_and_flac_splits_leave_only_the_mp3_stems(self) -> None:
        for suffix in (".wav", ".flac"):
            with self.subTest(suffix=suffix):
                leftovers, raised = self._run(None, RuntimeError("unused"), suffix)
                self.assertIsNone(raised)
                self.assertEqual(
                    leftovers, ["other_vocals.mp3", "song.mp3", "song_instrumental.mp3", "song_vocals.mp3"]
                )

    def test_first_transcode_failure_removes_wav_intermediates(self) -> None:
        leftovers, raised = self._run("stem", RuntimeError("ffmpeg failed"))
        self.assertIsInstance(raised, HTTPException)
        self.assertEqual(getattr(raised, "status_code", None), 500)
        self.assertEqual(leftovers, ["other_vocals.mp3", "song.mp3"])

    def test_second_transcode_failure_leaves_no_intermediates_or_half_pair(self) -> None:
        leftovers, raised = self._run("backing", RuntimeError("ffmpeg failed"))
        self.assertIsInstance(raised, HTTPException)
        self.assertEqual(getattr(raised, "status_code", None), 500)
        # The first stem's MP3 is removed by _processing_attempt, so no half pair stays.
        self.assertEqual(leftovers, ["other_vocals.mp3", "song.mp3"])

    def test_unrelated_cached_mp3_survives_failure(self) -> None:
        leftovers, _raised = self._run("stem", RuntimeError("ffmpeg failed"))
        self.assertIn("other_vocals.mp3", leftovers)

    def test_cancellation_during_finalize_still_cleans_up(self) -> None:
        leftovers, raised = self._run("backing", asyncio.CancelledError())
        self.assertIsInstance(raised, asyncio.CancelledError)
        self.assertEqual(leftovers, ["other_vocals.mp3", "song.mp3"])


if __name__ == "__main__":
    unittest.main()
