#!/usr/bin/env python3
#
# tests/test_speedtest.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Speedtest scheduling, switching off and live state; no network."""

import asyncio
import queue
import tempfile
import threading
from pathlib import Path
from unittest.mock import AsyncMock, patch

from gillbates_speedtest import SpeedtestBusyError, SpeedtestCooldownError

from app.runtime import speedtest
from app.utils.db import get_job, insert_job, set_settings
from app.workers import worker
from tests._support import IsolatedDbTestCase, WebAppTestCase

_OK = {
    "status": "ok",
    "download_mbit": 100.0,
    "upload_mbit": 40.0,
    "rtt_ms": 10.0,
    "jitter_ms": 1.0,
    "server": "Example",
}


class SpeedtestTests(IsolatedDbTestCase):
    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(speedtest, "get_data_dir", lambda: Path(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(setattr, speedtest, "_last", None)

    def test_cancelling_an_unstarted_manual_run_releases_its_lease(self) -> None:
        async def scenario() -> None:
            await speedtest.start_manual_run()
            await speedtest.cancel_manual_run()
            lease = await speedtest._acquire()
            await lease.arelease()

        run = AsyncMock()
        with patch.object(speedtest, "run_speedtest", run):
            asyncio.run(scenario())
        run.assert_not_awaited()

    def test_task_creation_failure_releases_the_manual_lease(self) -> None:
        create_task = asyncio.create_task

        def fail_manual_task(coroutine, *, name=None):
            if name == "speedtest-manual":
                raise RuntimeError("task creation failed")
            return create_task(coroutine, name=name)

        async def scenario() -> None:
            with patch.object(speedtest.asyncio, "create_task", side_effect=fail_manual_task):
                with self.assertRaisesRegex(RuntimeError, "task creation failed"):
                    await speedtest.start_manual_run()
            lease = await speedtest._acquire()
            await lease.arelease()

        asyncio.run(scenario())

    def test_cancelling_a_running_manual_measurement_releases_its_lease(self) -> None:
        async def scenario() -> None:
            started = asyncio.Event()

            async def measure(**_kwargs):
                started.set()
                await asyncio.Event().wait()

            with patch.object(speedtest, "run_speedtest", measure):
                await speedtest.start_manual_run()
                await asyncio.wait_for(started.wait(), 1.0)
                await speedtest.cancel_manual_run()
            self.assertFalse(speedtest.snapshot()["running"])
            self.assertEqual(speedtest.snapshot()["error"], "Measurement cancelled")
            lease = await speedtest._acquire()
            await lease.arelease()

        asyncio.run(scenario())

    def test_unexpected_measurement_failure_publishes_an_error_and_preserves_the_last_result(self) -> None:
        previous = {"measured_at": "earlier", "download_mbit": 10.0}
        states = []
        with (
            patch.object(speedtest, "_last", previous),
            patch.object(speedtest, "_publisher", states.append),
            patch.object(speedtest, "run_speedtest", AsyncMock(side_effect=RuntimeError("worker failed"))),
        ):
            self.assertFalse(asyncio.run(speedtest.measure()))
        self.assertFalse(states[-1]["running"])
        self.assertTrue(states[-1]["error"])
        self.assertIs(states[-1]["result"], previous)

    def test_scheduler_retries_a_failed_settings_read(self) -> None:
        delays = []

        async def sleep(_wake, delay):
            delays.append(delay)
            if len(delays) == 2:
                raise asyncio.CancelledError

        with (
            patch.object(
                speedtest, "get_settings", side_effect=[RuntimeError("read failed"), {"speedtest_enabled": True}]
            ),
            patch.object(speedtest, "measure", AsyncMock(return_value=True)) as measure,
            patch.object(speedtest, "_sleep_until_rescheduled", sleep),
            self.assertRaises(asyncio.CancelledError),
        ):
            asyncio.run(speedtest.speedtest_daemon())
        self.assertEqual(delays, [speedtest.RETRY_DELAY_SECONDS, speedtest.INTERVAL_SECONDS])
        measure.assert_awaited_once()

    def test_measures_at_start_then_retries_sooner_than_the_daily_interval(self) -> None:
        delays: list[float | None] = []

        async def sleep(_wake, delay):
            delays.append(delay)
            if len(delays) == 2:
                raise asyncio.CancelledError

        run = AsyncMock(side_effect=[{"status": "error", "reason": "offline"}, _OK])
        with (
            patch.object(speedtest, "run_speedtest", run),
            patch.object(speedtest, "_sleep_until_rescheduled", sleep),
            self.assertRaises(asyncio.CancelledError),
        ):
            asyncio.run(speedtest.speedtest_daemon())

        self.assertEqual(delays, [speedtest.RETRY_DELAY_SECONDS, speedtest.INTERVAL_SECONDS])
        self.assertEqual(speedtest.snapshot()["result"]["download_mbit"], 100.0)

    def test_the_setting_stops_scheduled_measurements(self) -> None:
        set_settings({"speedtest_enabled": False})
        run = AsyncMock()

        async def scenario() -> None:
            task = asyncio.create_task(speedtest.speedtest_daemon())
            await asyncio.sleep(0.2)
            task.cancel()

        with patch.object(speedtest, "run_speedtest", run):
            asyncio.run(scenario())
        run.assert_not_awaited()

    def test_publishes_progress_and_keeps_the_result_across_restarts(self) -> None:
        states: list[dict] = []
        previous = speedtest._publisher
        speedtest.set_publisher(states.append)
        self.addCleanup(speedtest.set_publisher, previous)

        async def run(*, progress_callback, country_resolver):
            await progress_callback({"phase": "download", "progress": 0.5, "message": "", "detail": {"mbps": 90.0}})
            return _OK

        with patch.object(speedtest, "run_speedtest", run):
            self.assertTrue(asyncio.run(speedtest.measure()))

        self.assertEqual([state["running"] for state in states], [True, True, False])
        self.assertEqual(states[1]["progress"]["mbps"], 90.0)
        speedtest._last = None
        speedtest.restore_last_result()
        self.assertEqual(speedtest.snapshot()["result"]["upload_mbit"], 40.0)

    def test_downloads_block_manual_and_scheduled_measurements(self) -> None:
        async def scenario() -> None:
            self.assertTrue(speedtest.bandwidth_gate.start_download(threading.Event()))
            try:
                with self.assertRaises(speedtest.DownloadsActiveError):
                    await speedtest.start_manual_run()
                self.assertFalse(await speedtest.measure())
            finally:
                speedtest.bandwidth_gate.finish_download()

        with patch.object(speedtest, "run_speedtest", AsyncMock()) as run:
            asyncio.run(scenario())
        run.assert_not_awaited()

    def test_worker_parks_a_job_until_measurement_finishes(self) -> None:
        job = ("11111111-1111-1111-1111-111111111111", "https://example.com/v", "audio", "max")
        insert_job(*job, "queued")
        jobs = queue.Queue()
        jobs.put(job)
        waiting = threading.Event()
        processed = threading.Event()
        gate = speedtest.bandwidth_gate
        start_download = gate.start_download

        def wait_for_gate(shutdown):
            waiting.set()
            return start_download(shutdown)

        def process(_job):
            processed.set()
            worker._shutdown_event.set()

        self.assertTrue(gate.start_measurement())
        thread = None
        try:
            with (
                patch.object(worker, "get_job_queue", return_value=jobs),
                patch.object(worker, "process_job", side_effect=process),
                patch.object(gate, "start_download", side_effect=wait_for_gate),
                patch.object(worker, "_status_callback", None),
            ):
                thread = threading.Thread(target=worker.worker)
                thread.start()
                self.assertTrue(waiting.wait(2))
                self.assertFalse(processed.is_set())
                self.assertEqual(get_job(job[0])["status"], "queued")
                gate.finish_measurement()
                self.assertTrue(processed.wait(2))
                thread.join(2)
                self.assertFalse(thread.is_alive())
        finally:
            gate.finish_measurement()
            worker._shutdown_event.set()
            if thread:
                thread.join(2)
            worker._shutdown_event.clear()

    def test_the_environment_switches_it_off(self) -> None:
        for value, expected in (("false", False), ("0", False), ("true", True), ("", True)):
            with patch.dict("os.environ", {"SPEEDTEST_ENABLED": value}):
                self.assertIs(speedtest.speedtest_allowed(), expected, value)


class SpeedtestRouteTests(WebAppTestCase):
    def test_a_manual_run_is_refused_while_disabled_or_busy(self) -> None:
        headers = {"X-CSRF-Token": self._csrf()}
        self.assertEqual(self.client.post("/api/speedtest/run", headers=headers).status_code, 409)
        with (
            patch.object(speedtest, "speedtest_allowed", lambda: True),
            patch.object(speedtest, "start_manual_run", AsyncMock(side_effect=[None, SpeedtestBusyError("busy")])),
        ):
            self.assertEqual(self.client.post("/api/speedtest/run", headers=headers).status_code, 202)
            self.assertEqual(self.client.post("/api/speedtest/run", headers=headers).status_code, 409)

    def test_manual_run_reports_an_active_download(self) -> None:
        gate = speedtest.bandwidth_gate
        self.assertTrue(gate.start_download(threading.Event()))
        try:
            with patch.object(speedtest, "speedtest_allowed", lambda: True):
                response = self.client.post("/api/speedtest/run", headers={"X-CSRF-Token": self._csrf()})
            self.assertEqual(response.status_code, 409)
            self.assertIn("download", response.json()["detail"])
        finally:
            gate.finish_download()

    def test_a_run_during_the_cooldown_names_the_wait(self) -> None:
        with (
            patch.object(speedtest, "speedtest_allowed", lambda: True),
            patch.object(speedtest, "start_manual_run", AsyncMock(side_effect=SpeedtestCooldownError(12.3))),
        ):
            response = self.client.post("/api/speedtest/run", headers={"X-CSRF-Token": self._csrf()})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["Retry-After"], "13")
