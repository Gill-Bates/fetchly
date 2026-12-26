#!/usr/bin/env python3
#
# app/runtime/speedtest.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Bandwidth measurement: scheduled or on demand, with live progress."""

import asyncio
import json
import logging
import os
import sqlite3
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any, Final

from gillbates_speedtest import (
    ProgressEvent,
    SpeedtestBusyError,
    SpeedtestCooldownError,
    SpeedtestRunLease,
    acquire_speedtest_run_lease_async,
    run_speedtest,
)

from ..utils.boolean import parse_bool_text
from ..utils.db import get_settings, set_settings
from ..utils.fs import get_data_dir
from ..utils.geoip import resolve_server_location
from .bandwidth import bandwidth_gate

logger = logging.getLogger("fetchly.speedtest")

INTERVAL_SECONDS: Final = 86_400.0
RETRY_DELAY_SECONDS: Final = 900.0
_RESULT_SETTING = "speedtest_last_result"
_RESULT_KEYS = (
    "download_mbit",
    "upload_mbit",
    "rtt_ms",
    "jitter_ms",
    "server",
    "country_code",
    "server_city",
    "server_asn",
    "server_as_org",
    "tls_version",
    "tls_cipher",
)

_publisher: Callable[[dict[str, Any]], None] | None = None
_running = False
_progress: dict[str, Any] | None = None
_error: str | None = None
_last: dict[str, Any] | None = None
_wake: asyncio.Event | None = None
_manual_task: asyncio.Task[bool] | None = None
_manual_lease: SpeedtestRunLease | None = None


class DownloadsActiveError(Exception):
    """A measurement cannot start while a download worker is active."""


def speedtest_allowed() -> bool:
    """Return ``SPEEDTEST_ENABLED``, the deployment switch that defaults to on."""
    return parse_bool_text(os.environ.get("SPEEDTEST_ENABLED", "")) is not False


def set_publisher(publisher: Callable[[dict[str, Any]], None]) -> None:
    """Register who receives the state on every change; called on the event loop."""
    global _publisher
    _publisher = publisher


def snapshot() -> dict[str, Any]:
    """Return everything a client needs to render the current state."""
    return {
        "type": "speedtest",
        "running": _running,
        "progress": _progress,
        "error": _error,
        "result": _last,
    }


def restore_last_result() -> None:
    """Load the stored result of an earlier process."""
    global _last
    stored = get_settings(include_internal=True).get(_RESULT_SETTING)
    try:
        value = json.loads(stored) if stored else None
    except ValueError:
        logger.warning("Ignoring an unreadable stored speedtest result")
        value = None
    _last = value if isinstance(value, dict) else None


def _publish() -> None:
    if _publisher is not None:
        _publisher(snapshot())


async def _on_progress(event: ProgressEvent) -> None:
    global _progress
    mbps = (event.get("detail") or {}).get("mbps")
    _progress = {"phase": event["phase"], "progress": event["progress"], "message": event["message"], "mbps": mbps}
    _publish()


async def _acquire() -> SpeedtestRunLease:
    return await acquire_speedtest_run_lease_async(get_data_dir())


async def _execute(lease: SpeedtestRunLease) -> bool:
    """Run one measurement under *lease*; False means it failed."""
    global _running, _progress, _error, _last
    try:
        async with lease:
            _running, _progress, _error = True, None, None
            _publish()
            result = await run_speedtest(progress_callback=_on_progress, country_resolver=resolve_server_location)
            if result["status"] != "ok":
                _error = str(result["reason"])
                logger.warning("Speedtest failed: %s", _error)
                return False
            lease.mark_success()
        _last = {key: result.get(key) for key in _RESULT_KEYS} | {"measured_at": datetime.now(UTC).isoformat()}
        logger.info(
            "Speedtest: download %s Mbit/s, upload %s Mbit/s, ping %s ms, jitter %s ms, server %s",
            *(_last[key] for key in _RESULT_KEYS[:5]),
        )
        try:
            await asyncio.to_thread(set_settings, {_RESULT_SETTING: json.dumps(_last)}, allow_internal=True)
        except sqlite3.Error:
            logger.exception("Could not store the speedtest result")
        return True
    except asyncio.CancelledError:
        _error = "Measurement cancelled"
        raise
    except Exception:
        _error = "Measurement failed unexpectedly"
        logger.exception("Speedtest crashed")
        return False
    finally:
        _running, _progress = False, None
        _publish()


async def measure() -> bool:
    """Run one guarded measurement; False means it has to be retried."""
    if not bandwidth_gate.start_measurement():
        return False
    try:
        try:
            lease = await _acquire()
        except (SpeedtestBusyError, SpeedtestCooldownError) as exc:
            logger.debug("Speedtest postponed: %s", exc)
            return False
        return await _execute(lease)
    finally:
        bandwidth_gate.finish_measurement()


def _log_manual_failure(task: asyncio.Task[bool]) -> None:
    if not task.cancelled() and (exc := task.exception()) is not None:
        logger.error("Manual speedtest crashed", exc_info=exc)


async def start_manual_run() -> None:
    """Start a measurement in the background; raises when one is running or too recent."""
    global _manual_task, _manual_lease
    if not bandwidth_gate.start_measurement():
        raise DownloadsActiveError("A download or speedtest is already running")
    try:
        lease = await _acquire()
        measurement = _execute(lease)
        try:
            _manual_task = asyncio.create_task(measurement, name="speedtest-manual")
        except BaseException:
            measurement.close()
            await lease.arelease()
            raise
    except BaseException:
        bandwidth_gate.finish_measurement()
        raise
    _manual_lease = lease
    _manual_task.add_done_callback(lambda _task: bandwidth_gate.finish_measurement())
    _manual_task.add_done_callback(_log_manual_failure)


async def cancel_manual_run() -> None:
    """Stop a running manual measurement at shutdown."""
    global _manual_task, _manual_lease
    try:
        if _manual_task is not None and not _manual_task.done():
            _manual_task.cancel()
            with suppress(asyncio.CancelledError):
                await _manual_task
    finally:
        # An unstarted task cannot release the lease through _execute's context manager.
        if _manual_lease is not None:
            await _manual_lease.arelease()
        _manual_task, _manual_lease = None, None


def reschedule() -> None:
    """Let the scheduler re-read the setting; call on the event loop."""
    if _wake is not None:
        _wake.set()


async def _sleep_until_rescheduled(wake: asyncio.Event, delay: float | None) -> None:
    with suppress(TimeoutError):
        await asyncio.wait_for(wake.wait(), delay)


async def speedtest_daemon() -> None:
    """While scheduled, measure now and then daily; a failed run is retried sooner."""
    global _wake
    _wake = asyncio.Event()
    while True:
        _wake.clear()
        delay = None
        try:
            if (await asyncio.to_thread(get_settings))["speedtest_enabled"]:
                delay = INTERVAL_SECONDS if await measure() else RETRY_DELAY_SECONDS
        except Exception:
            logger.exception("Scheduled speedtest failed")
            delay = RETRY_DELAY_SECONDS
        await _sleep_until_rescheduled(_wake, delay)
