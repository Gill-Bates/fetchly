#!/usr/bin/env python3
#
# app/runtime/speedtest.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Bandwidth measurement at application start and once a day."""

import asyncio
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from gillbates_speedtest import (
    SpeedtestBusyError,
    SpeedtestCooldownError,
    acquire_speedtest_run_lease_async,
    run_speedtest,
)

from ..utils.boolean import parse_bool_text
from ..utils.fs import get_data_dir

logger = logging.getLogger("fetchly.speedtest")

INTERVAL_SECONDS: Final = 86_400.0
RETRY_DELAY_SECONDS: Final = 900.0


@dataclass(frozen=True)
class SpeedtestMeasurement:
    download_mbit: float
    upload_mbit: float
    ping_ms: float
    jitter_ms: float
    server: str
    measured_at: datetime


_last_measurement: SpeedtestMeasurement | None = None


def speedtest_enabled() -> bool:
    """Return ``SPEEDTEST_ENABLED``, which defaults to on."""
    return parse_bool_text(os.environ.get("SPEEDTEST_ENABLED", "")) is not False


def last_measurement() -> SpeedtestMeasurement | None:
    """Return the newest successful measurement of this process."""
    return _last_measurement


async def measure() -> bool:
    """Run one guarded measurement; False means it has to be retried."""
    global _last_measurement
    try:
        lease = await acquire_speedtest_run_lease_async(get_data_dir())
    except (SpeedtestBusyError, SpeedtestCooldownError) as exc:
        logger.debug("Speedtest postponed: %s", exc)
        return False
    async with lease:
        result = await run_speedtest()
        if result["status"] != "ok":
            logger.warning("Speedtest failed: %s", result["reason"])
            return False
        lease.mark_success()
    _last_measurement = SpeedtestMeasurement(
        download_mbit=result["download_mbit"],
        upload_mbit=result["upload_mbit"],
        ping_ms=result["rtt_ms"],
        jitter_ms=result["jitter_ms"],
        server=result["server"] or "",
        measured_at=datetime.now(UTC),
    )
    logger.info(
        "Speedtest: download %s Mbit/s, upload %s Mbit/s, ping %s ms, jitter %s ms, server %s",
        _last_measurement.download_mbit,
        _last_measurement.upload_mbit,
        _last_measurement.ping_ms,
        _last_measurement.jitter_ms,
        _last_measurement.server,
    )
    return True


async def speedtest_daemon() -> None:
    """Measure now and then daily; a failed run is retried sooner."""
    while True:
        succeeded = await measure()
        await asyncio.sleep(INTERVAL_SECONDS if succeeded else RETRY_DELAY_SECONDS)
