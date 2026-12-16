#!/usr/bin/env python3
#
# app/runtime/gunicorn_logging.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Server log format shared by Gunicorn and the Uvicorn dev server (``run.py``)."""

import logging
import re
import time
from typing import Final

from gunicorn.glogging import Logger

LOG_FORMAT: Final = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
LOG_DATEFMT: Final = "%Y-%m-%dT%H:%M:%SZ"

_ROUTINE_PATH: Final = re.compile(r"/static/|/(?:health|events|api/jobs/[^/?]+/events)(?:\?|$)")


class RoutineAccessFilter(logging.Filter):
    """Demote successful asset, SSE and health-check access lines to DEBUG.

    Uvicorn logs access lines with the args ``(client, method, path, http_version, status)``.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if not isinstance(args, tuple) or len(args) != 5:
            return True
        path, status = args[2], args[4]
        if not isinstance(status, int) or not (200 <= status < 300 or status == 304):
            return True
        if not isinstance(path, str) or not _ROUTINE_PATH.match(path):
            return True
        # Gunicorn pins its access logger to INFO, so LOG_LEVEL is read from the error logger.
        if not logging.getLogger("uvicorn.error").isEnabledFor(logging.DEBUG):
            return False
        record.levelno = logging.DEBUG
        record.levelname = logging.getLevelName(logging.DEBUG)
        return True


def install_access_log_filter() -> None:
    """Attach :class:`RoutineAccessFilter` to ``uvicorn.access`` once."""
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(existing, RoutineAccessFilter) for existing in access.filters):
        access.addFilter(RoutineAccessFilter())


class UtcFormatter(logging.Formatter):
    """Formatter whose ``%(asctime)s`` is UTC, independent of the host ``TZ``."""

    # Server logs have no viewer locale; UTC keeps them comparable across hosts.
    converter = time.gmtime


class FetchlyGunicornLogger(Logger):
    """Format Gunicorn and Uvicorn worker logs consistently, timestamps in UTC."""

    error_fmt = LOG_FORMAT
    access_fmt = error_fmt
    datefmt = LOG_DATEFMT

    def setup(self, cfg) -> None:
        super().setup(cfg)
        formatter = UtcFormatter(self.access_fmt, self.datefmt)
        for target in (self.error_log, self.access_log):
            for handler in target.handlers:
                if getattr(handler, "_gunicorn", False):
                    handler.setFormatter(formatter)
