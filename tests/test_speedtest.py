#!/usr/bin/env python3
#
# tests/test_speedtest.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Speedtest scheduling: at start, daily, with a sooner retry; no network."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.runtime import speedtest

_OK = {
    "status": "ok",
    "download_mbit": 100.0,
    "upload_mbit": 40.0,
    "rtt_ms": 10.0,
    "jitter_ms": 1.0,
    "server": "Example",
}


class SpeedtestTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(speedtest, "get_data_dir", lambda: Path(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(setattr, speedtest, "_last_measurement", None)

    def test_measures_at_start_then_retries_sooner_than_the_daily_interval(self) -> None:
        sleeps: list[float] = []

        async def sleep(seconds: float) -> None:
            sleeps.append(seconds)
            if len(sleeps) == 2:
                raise asyncio.CancelledError

        run = AsyncMock(side_effect=[{"status": "error", "reason": "offline"}, _OK])
        with (
            patch.object(speedtest, "run_speedtest", run),
            patch.object(speedtest.asyncio, "sleep", sleep),
            self.assertRaises(asyncio.CancelledError),
        ):
            asyncio.run(speedtest.speedtest_daemon())

        self.assertEqual(sleeps, [speedtest.RETRY_DELAY_SECONDS, speedtest.INTERVAL_SECONDS])
        self.assertEqual(speedtest.last_measurement().download_mbit, 100.0)

    def test_the_environment_switches_it_off(self) -> None:
        for value, expected in (("false", False), ("0", False), ("true", True), ("", True)):
            with patch.dict("os.environ", {"SPEEDTEST_ENABLED": value}):
                self.assertIs(speedtest.speedtest_enabled(), expected, value)
