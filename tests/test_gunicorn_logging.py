#!/usr/bin/env python3
#
# tests/test_gunicorn_logging.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

import logging
import time
import unittest
from pathlib import Path

from gunicorn.config import Config

from app.runtime.gunicorn_logging import FetchlyGunicornLogger, RoutineAccessFilter, install_access_log_filter
from run import RedactingFormatter, _build_log_config


def _access_record(path: str, status: int) -> logging.LogRecord:
    return logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("203.0.113.7:0", "GET", path, "1.1", status),
        None,
    )


class RoutineAccessFilterTests(unittest.TestCase):
    ROUTINE = ("/static/style.css?v=aa983396", "/events", "/api/jobs/abc/events", "/health")

    def setUp(self) -> None:
        error_logger = logging.getLogger("uvicorn.error")
        self.addCleanup(error_logger.setLevel, error_logger.level)
        error_logger.setLevel(logging.INFO)
        self.filter = RoutineAccessFilter()

    def test_routine_success_is_dropped_above_debug(self) -> None:
        for path in self.ROUTINE:
            for status in (200, 206, 304):
                self.assertFalse(self.filter.filter(_access_record(path, status)), (path, status))

    def test_routine_success_is_logged_as_debug_at_debug(self) -> None:
        logging.getLogger("uvicorn.error").setLevel(logging.DEBUG)
        record = _access_record("/static/js/main.js", 200)
        self.assertTrue(self.filter.filter(record))
        self.assertEqual((record.levelno, record.levelname), (logging.DEBUG, "DEBUG"))

    def test_other_requests_and_failures_stay_info(self) -> None:
        for path, status in (
            ("/", 200),
            ("/api/jobs", 200),
            ("/eventsx", 200),
            ("/healthcheck", 200),
            ("/static/missing.css", 404),
            ("/events", 429),
            ("/health", 503),
        ):
            record = _access_record(path, status)
            self.assertTrue(self.filter.filter(record), (path, status))
            self.assertEqual(record.levelno, logging.INFO, (path, status))

    def test_install_attaches_one_filter(self) -> None:
        access = logging.getLogger("uvicorn.access")
        self.addCleanup(setattr, access, "filters", list(access.filters))
        install_access_log_filter()
        install_access_log_filter()
        self.assertEqual(sum(isinstance(f, RoutineAccessFilter) for f in access.filters), 1)


class GunicornLoggingTests(unittest.TestCase):
    def test_uvicorn_handlers_use_the_global_log_format(self) -> None:
        loggers = [logging.getLogger("gunicorn.error"), logging.getLogger("gunicorn.access")]
        original_state = [(logger, list(logger.handlers), logger.level, logger.propagate) for logger in loggers]
        self.addCleanup(self._restore_loggers, original_state)

        config = Config()
        config.set("errorlog", "-")
        config.set("accesslog", "-")
        logger = FetchlyGunicornLogger(config)
        run_formatter = _build_log_config(log_level="INFO", use_colors=False)["formatters"]["redacted"]

        for target in (logger.error_log, logger.access_log):
            handler = next(handler for handler in target.handlers if getattr(handler, "_gunicorn", False))
            formatter = handler.formatter
            self.assertIsNotNone(formatter)
            self.assertEqual(formatter._style._fmt, run_formatter["format"])
            self.assertEqual(formatter.datefmt, run_formatter["datefmt"])
            # Logs carry UTC, whatever TZ the host or container sets.
            self.assertIs(formatter.converter, time.gmtime)

    def test_uvicorn_formatter_writes_iso_utc_timestamps(self) -> None:
        config = _build_log_config(log_level="INFO", use_colors=False)["formatters"]["redacted"]
        formatter = RedactingFormatter(config["format"], config["datefmt"])
        record = logging.makeLogRecord({"msg": "hello", "created": 0.0})
        self.assertTrue(formatter.format(record).startswith("1970-01-01T00:00:00Z - "))

    def test_entrypoint_uses_the_custom_logger(self) -> None:
        entrypoint = Path(__file__).resolve().parents[1] / "docker" / "entrypoint.sh"
        self.assertIn("--logger-class app.runtime.gunicorn_logging.FetchlyGunicornLogger", entrypoint.read_text())

    @staticmethod
    def _restore_loggers(original_state: list[tuple[logging.Logger, list[logging.Handler], int, bool]]) -> None:
        for logger, handlers, level, propagate in original_state:
            logger.handlers[:] = handlers
            logger.setLevel(level)
            logger.propagate = propagate
