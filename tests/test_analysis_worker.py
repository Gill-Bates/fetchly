#!/usr/bin/env python3
#
# tests/test_analysis_worker.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Analysis worker contracts: result caching, naming, and shutdown response."""

import multiprocessing
import os
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

from app.audio import analysis, cache
from app.audio.analysis import AudioAnalysisResult
from app.audio.bpm import BPMResult
from app.utils.db import DOWNLOADABLE_STATUSES, get_audio_analysis_cache, get_job, insert_job
from app.workers import analysis_worker
from tests._support import IsolatedDbTestCase

JOB = ("22222222-2222-2222-2222-222222222222", "https://example.com/a", "audio", "max")


class AnalysisResultTests(unittest.TestCase):
    def test_unusable_tempo_has_no_confidence(self) -> None:
        for tempo in (0.0, -1.0, 0.4, float("nan"), float("inf")):
            with self.subTest(tempo=tempo):
                with (
                    patch.object(Path, "is_file", return_value=True),
                    patch.object(analysis, "extract_bpm_cascade", return_value=BPMResult(tempo, 0.8)),
                ):
                    self.assertEqual(
                        analysis.extract_analysis(Path("audio.wav")),
                        AudioAnalysisResult(bpm=None, confidence=None),
                    )

    def test_usable_tempo_keeps_rounded_confidence(self) -> None:
        with (
            patch.object(Path, "is_file", return_value=True),
            patch.object(analysis, "extract_bpm_cascade", return_value=BPMResult(93.6, 0.876543)),
        ):
            self.assertEqual(
                analysis.extract_analysis(Path("audio.wav")),
                AudioAnalysisResult(bpm=94, confidence=0.8765),
            )


class AnalysisCacheTests(IsolatedDbTestCase):
    def test_unusable_tempo_is_persisted_without_confidence(self) -> None:
        for tempo in (None, 0, -1):
            with self.subTest(tempo=tempo):
                self.assertTrue(cache.store_cache("audio-hash", tempo, 0.8))
                row = get_audio_analysis_cache("audio-hash")
                assert row is not None
                self.assertIsNone(row["bpm"])
                self.assertIsNone(row["bpm_confidence"])
                self.assertEqual(cache.get_cached("audio-hash"), {"bpm": None, "bpm_confidence": None})

    def test_cached_missing_tempo_does_not_reintroduce_positive_confidence(self) -> None:
        with patch.object(cache, "get_audio_analysis_cache", return_value={"bpm": None, "bpm_confidence": 0.8}):
            self.assertEqual(cache.get_cached("audio-hash"), {"bpm": None, "bpm_confidence": None})

    def test_usable_tempo_and_confidence_round_trip(self) -> None:
        self.assertTrue(cache.store_cache("audio-hash", 94, 0.8))
        self.assertEqual(cache.get_cached("audio-hash"), {"bpm": 94, "bpm_confidence": 0.8})


def _child_with_descendant(connection: object) -> None:
    os.setsid()
    descendant = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    connection.send((os.getpid(), descendant.pid))
    time.sleep(60)


class _FakeProcess:
    """Minimal stand-in for a multiprocessing child (see _await_process)."""

    def __init__(self, *, alive: bool = True, stubborn: bool = False) -> None:
        self._alive = alive
        self._stubborn = stubborn
        self.pid = 4242
        self.terminated = False
        self.killed = False
        self.join_timeouts: list[float | None] = []

    def is_alive(self) -> bool:
        return self._alive

    def join(self, timeout: float | None = None) -> None:
        self.join_timeouts.append(timeout)

    def terminate(self) -> None:
        self.terminated = True
        if not self._stubborn:
            self._alive = False

    def kill(self) -> None:
        self.killed = True
        if not self._stubborn:
            self._alive = False


class AwaitProcessTests(unittest.TestCase):
    """The parent must react to a shutdown instead of waiting out the timeout."""

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(analysis_worker._shutdown_event.clear)

    def test_a_shutdown_ends_the_child_and_aborts_the_wait(self) -> None:
        process = _FakeProcess()
        analysis_worker._shutdown_event.set()

        # A one-hour timeout must not delay this: the shutdown check comes first.
        with self.assertRaises(analysis_worker.AnalysisInterruptedError):
            analysis_worker._await_process(process, 3600.0)

        self.assertTrue(process.terminated)

    def test_an_overrun_child_is_ended_and_reported_as_a_timeout(self) -> None:
        process = _FakeProcess()

        with self.assertRaises(TimeoutError):
            analysis_worker._await_process(process, 0.0)

        self.assertTrue(process.terminated)

    def test_a_finished_child_returns_without_being_signalled(self) -> None:
        process = _FakeProcess(alive=False)

        analysis_worker._await_process(process, 3600.0)

        self.assertFalse(process.terminated)
        self.assertFalse(process.killed)

    def test_a_child_surviving_sigkill_never_gets_an_unbounded_join(self) -> None:
        process = _FakeProcess(stubborn=True)

        with patch.object(analysis_worker.logger, "error"):
            analysis_worker._stop_process(process)  # type: ignore[arg-type]

        self.assertEqual(process.join_timeouts, [5, 5])


class StopAnalysisWorkersTests(unittest.TestCase):
    def test_registered_children_are_terminated(self) -> None:
        process = _FakeProcess()
        with analysis_worker._active_analysis_processes_lock:
            analysis_worker._active_analysis_processes.add(process)  # type: ignore[arg-type]
        self.addCleanup(analysis_worker._active_analysis_processes.discard, process)  # type: ignore[arg-type]
        self.addCleanup(analysis_worker._shutdown_event.clear)

        analysis_worker.stop_analysis_workers(timeout=0.1)

        self.assertTrue(process.terminated)

    def _start_process_group(self) -> tuple[multiprocessing.Process, int]:
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe(duplex=False)
        process = context.Process(target=_child_with_descendant, args=(child,))
        process.start()
        child.close()
        self.addCleanup(parent.close)
        self.addCleanup(process.close)
        self.addCleanup(self._forget_process_group, process)
        self.addCleanup(self._stop_if_alive, process)
        self.assertTrue(parent.poll(5), "analysis child did not start")
        _, descendant_pid = parent.recv()
        with analysis_worker._analysis_process_group_lock:
            analysis_worker._analysis_process_group_pids.add(process.pid)
        return process, descendant_pid

    @staticmethod
    def _forget_process_group(process: multiprocessing.Process) -> None:
        with analysis_worker._analysis_process_group_lock:
            if process.pid is not None:
                analysis_worker._analysis_process_group_pids.discard(process.pid)

    @staticmethod
    def _stop_if_alive(process: multiprocessing.Process) -> None:
        if process.is_alive():
            analysis_worker._stop_process(process)

    def _assert_descendant_stopped(self, descendant_pid: int) -> None:
        try:
            stat = Path(f"/proc/{descendant_pid}/stat").read_text()
        except FileNotFoundError, ProcessLookupError:
            # Reaped between open() and read(): the descendant is gone.
            return
        state = stat.rsplit(")", 1)[1].split()[0]
        # Z (zombie) and X (dead, about to vanish) are both terminated; which one
        # shows depends on when the runner's init reaps the orphan.
        self.assertIn(state, {"Z", "X"})

    def test_analysis_timeout_stops_its_subprocess_group(self) -> None:
        process, descendant_pid = self._start_process_group()
        with self.assertRaises(TimeoutError):
            analysis_worker._await_process(process, 0)
        self.assertFalse(process.is_alive())
        self._assert_descendant_stopped(descendant_pid)

    def test_analysis_shutdown_stops_its_subprocess_group(self) -> None:
        process, descendant_pid = self._start_process_group()
        analysis_worker._shutdown_event.set()
        self.addCleanup(analysis_worker._shutdown_event.clear)
        with self.assertRaises(analysis_worker.AnalysisInterruptedError):
            analysis_worker._await_process(process, 60)
        self.assertFalse(process.is_alive())
        self._assert_descendant_stopped(descendant_pid)

    def test_stopping_analysis_process_group_ends_its_subprocess(self) -> None:
        process, descendant_pid = self._start_process_group()
        try:
            analysis_worker._stop_process(process)
            self.assertFalse(process.is_alive())
            self._assert_descendant_stopped(descendant_pid)
        finally:
            self._stop_if_alive(process)


class _FinishedProcess(_FakeProcess):
    """A child that already ended without leaving a result."""

    def __init__(self) -> None:
        super().__init__(alive=False)

    def start(self) -> None:
        return None


class _FakeEvent:
    def __init__(self, ready: bool) -> None:
        self._ready = ready

    def wait(self, _timeout: float | None = None) -> bool:
        return self._ready


def _fake_context(*, session_ready: bool = True) -> SimpleNamespace:
    def pipe(duplex: bool = False):
        reader, writer = multiprocessing.Pipe(duplex=duplex)
        # Closing the writer unsent makes poll() True and recv() raise EOFError.
        writer.close()
        return reader, writer

    return SimpleNamespace(
        Pipe=pipe,
        Event=lambda: _FakeEvent(session_ready),
        Process=lambda **_kwargs: _FinishedProcess(),
    )


class ExtractAnalysisShutdownTests(unittest.TestCase):
    """A child that ends without a result is an interruption only during shutdown."""

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(analysis_worker._shutdown_event.clear)

    def _extract(self, *, session_ready: bool = True) -> None:
        with (
            patch.object(
                analysis_worker.multiprocessing, "get_context", return_value=_fake_context(session_ready=session_ready)
            ),
            patch.object(analysis_worker, "_stop_process"),
            patch.object(analysis_worker, "_analysis_runtime_limits", return_value=(1, 60.0)),
        ):
            analysis_worker._extract_analysis_with_timeout(Path("unused.mp3"))

    def test_closed_pipe_during_shutdown_is_an_interruption(self) -> None:
        analysis_worker._shutdown_event.set()
        with self.assertRaises(analysis_worker.AnalysisInterruptedError):
            self._extract()

    def test_closed_pipe_without_shutdown_stays_an_error(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "without a result"):
            self._extract()

    def test_missing_session_during_shutdown_is_an_interruption(self) -> None:
        analysis_worker._shutdown_event.set()
        with self.assertRaises(analysis_worker.AnalysisInterruptedError):
            self._extract(session_ready=False)

    def test_missing_session_without_shutdown_stays_an_error(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "process session"):
            self._extract(session_ready=False)


class WorkerLoopErrorHandlingTests(IsolatedDbTestCase):
    """An analysis crash/timeout must not strand an already-downloaded file.

    Regression coverage for the K1 review finding: the previous behavior
    finalized the job as "error", which is outside DOWNLOADABLE_STATUSES
    (app/utils/db.py) and RETRYABLE_STATUSES treats "error" as a from-scratch
    redownload (static/js/config.js) - so a perfectly good file became
    unreachable and its only "fix" was to discard and redownload it.
    """

    def setUp(self) -> None:
        super().setUp()
        self.job_id = "33333333-3333-3333-3333-333333333333"
        insert_job(self.job_id, "https://example.com/a", "audio", "max", "analysis")
        patcher = patch.object(analysis_worker, "_status_callback", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run_one_failing_job(self, exc: BaseException) -> None:
        job = analysis_worker.AnalysisJob(job_id=self.job_id, file_path=Path(self._tmp.name) / "missing-ok.opus")
        queue_obj = analysis_worker.get_analysis_queue()
        queue_obj.put(job)
        queue_obj.put(analysis_worker._SHUTDOWN_SENTINEL)

        with patch.object(analysis_worker, "_handle_analysis_job", side_effect=exc):
            analysis_worker._worker_loop()

    def test_an_unexpected_exception_still_leaves_the_job_downloadable(self) -> None:
        self._run_one_failing_job(RuntimeError("boom"))

        job = get_job(self.job_id)
        assert job is not None
        self.assertEqual(job["status"], "done")
        self.assertIn(job["status"], DOWNLOADABLE_STATUSES)
        self.assertIsNotNone(job["finished_at"])

    def test_an_analysis_timeout_still_leaves_the_job_downloadable(self) -> None:
        self._run_one_failing_job(TimeoutError("Audio analysis exceeded time limit (300s)"))

        job = get_job(self.job_id)
        assert job is not None
        self.assertEqual(job["status"], "done")
        self.assertIn(job["status"], DOWNLOADABLE_STATUSES)


class ApplyAnalysisTests(IsolatedDbTestCase):
    """What a completed analysis writes to the cache, the row, and the disk."""

    def setUp(self) -> None:
        super().setUp()
        self.job_id = JOB[0]
        insert_job(*JOB, "analysis")
        self.audio = Path(self._tmp.name) / "Some Track.source.opus"
        self.audio.write_bytes(b"not really audio")
        self.job = analysis_worker.AnalysisJob(job_id=self.job_id, file_path=self.audio)
        patcher = patch.object(analysis_worker, "_status_callback", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, result: AudioAnalysisResult) -> None:
        with (
            patch.object(analysis_worker, "_extract_analysis_with_timeout", return_value=result),
            # The governor is configured at application startup, not in a unit test.
            patch.object(
                type(analysis_worker.governor),
                "analysis_semaphore_sync",
                new_callable=PropertyMock,
                return_value=threading.Semaphore(1),
            ),
        ):
            analysis_worker._apply_analysis(self.job)

    def _audio_hash(self) -> str:
        job = get_job(self.job_id)
        assert job is not None
        return str(job["audio_hash"])

    def test_a_detected_bpm_is_cached(self) -> None:
        self._run(AudioAnalysisResult(bpm=94, confidence=0.8))

        row = get_audio_analysis_cache(self._audio_hash())
        assert row is not None
        self.assertEqual(row["bpm"], 94)

    def test_a_run_without_a_usable_bpm_is_cached_too(self) -> None:
        # Otherwise every later download of the same audio repeats the full
        # detector cascade just to reach the same "no BPM" answer.
        self._run(AudioAnalysisResult(bpm=None, confidence=0.1))

        row = get_audio_analysis_cache(self._audio_hash())
        assert row is not None
        self.assertIsNone(row["bpm"])

    def test_the_stored_file_keeps_its_name(self) -> None:
        # app/audio/naming.py owns the BPM tag, and it only ever decorates the
        # download name: the ".source" marker the media routes key off has to
        # stay at the end of the stem on disk.
        self._run(AudioAnalysisResult(bpm=94, confidence=0.8))

        self.assertTrue(self.audio.is_file())
        self.assertEqual(self.audio.stem, "Some Track.source")

    def test_the_job_reaches_analysis_done(self) -> None:
        self._run(AudioAnalysisResult(bpm=94, confidence=0.8))

        job = get_job(self.job_id)
        assert job is not None
        self.assertEqual(job["status"], "analysis_done")
        self.assertEqual(job["bpm"], 94)
        self.assertIsNotNone(job["finished_at"])
