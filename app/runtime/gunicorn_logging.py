#!/usr/bin/env python3
#
# app/runtime/gunicorn_logging.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Server log format shared by Gunicorn and the Uvicorn dev server (``run.py``)."""

import logging
import time
from typing import Final

from gunicorn.glogging import Logger

LOG_FORMAT: Final = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
LOG_DATEFMT: Final = "%Y-%m-%dT%H:%M:%SZ"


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
