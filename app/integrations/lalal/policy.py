#!/usr/bin/env python3
#
# app/integrations/lalal/policy.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Shared product rules for Lalal.ai processing."""

import logging
import math
import sqlite3
from collections.abc import Mapping
from typing import Any, Final

from ...audio.naming import apply_bpm_tag
from ...utils.db import get_settings, setting_default

logger = logging.getLogger(__name__)

LALAL_MAX_DURATION_SECONDS: Final[int] = 600
LALAL_MAX_DURATION_MINUTES: Final[int] = LALAL_MAX_DURATION_SECONDS // 60
# Stored in the settings table while the account balance is not known (db.py keeps the same default).
LALAL_MINUTES_UNKNOWN: Final[int] = -1


def minutes_from_setting(value: Any) -> float | None:
    """Read the cached balance setting; None when the balance is unknown."""
    # Not `value or UNKNOWN`: 0 is a real, exhausted balance.
    if value is None or isinstance(value, bool):
        return None
    try:
        minutes = float(value)
    except TypeError, ValueError, OverflowError:
        return None
    return minutes if math.isfinite(minutes) and minutes >= 0 else None


def minutes_to_setting(minutes: float | None) -> float:
    """Encode a balance for the settings table; None becomes the unknown sentinel."""
    return LALAL_MINUTES_UNKNOWN if minutes is None else minutes


def cached_minutes_left(settings: Mapping[str, Any]) -> float | None:
    """The last known balance from a settings mapping; None when it is unknown."""
    return minutes_from_setting(settings.get("lalalaai_minutes_left", LALAL_MINUTES_UNKNOWN))


def stem_download_name(base_name: str, stem: str, bpm: Any) -> str:
    """Name a Lalal.ai stem for download, tagged with the detected tempo.

    ``Some Track.source`` + 94 BPM becomes ``Some Track_94bpm.source_vocals.mp3``.
    The stem keeps its plain ``{base_name}_{stem}.mp3`` name on disk, which is
    what the cache lookup keys off.
    """
    return f"{apply_bpm_tag(base_name, bpm)}_{stem}.mp3"


_DEFAULT_LALAL_MAX_DOWNLOAD_GIB: Final[int] = setting_default("lalal_max_download_gib")
_BYTES_PER_GIB: Final[int] = 1024 * 1024 * 1024


def max_result_download_bytes() -> int:
    """Return the persisted maximum Lalal.ai result size in bytes (blocking SQLite read)."""
    try:
        settings = get_settings()
    except sqlite3.Error, OSError:
        logger.warning("Could not read Lalal download limit; falling back to default", exc_info=True)
        return _DEFAULT_LALAL_MAX_DOWNLOAD_GIB * _BYTES_PER_GIB

    max_download_gib = max(1, int(settings.get("lalal_max_download_gib", _DEFAULT_LALAL_MAX_DOWNLOAD_GIB)))
    return max_download_gib * _BYTES_PER_GIB
