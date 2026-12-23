#!/usr/bin/env python3
#
# app/audio/normalization.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Shared BPM normalization policy for all tempo detectors."""

import math
from typing import Final

BPM_MIN: Final[float] = 70.0
BPM_MAX: Final[float] = 180.0
# One octave beyond the range on each side: anything further out is not half/double time.
RAW_BPM_MIN: Final[float] = BPM_MIN / 2
RAW_BPM_MAX: Final[float] = BPM_MAX * 2


def is_plausible_raw_bpm(bpm: float) -> bool:
    """Tell whether an unfolded detector tempo is worth normalizing."""
    return RAW_BPM_MIN <= bpm <= RAW_BPM_MAX


def normalize_bpm(bpm: float) -> float:
    """Normalize a detector result into the supported musical BPM range.

    Tempo detectors commonly return binary multiples of the perceived tempo.
    Non-positive and non-finite detector results are represented as ``0.0``.
    """
    if not math.isfinite(bpm) or bpm <= 0:
        return 0.0

    # Stepwise, because BPM_MIN / bpm overflows for tiny inputs.
    while bpm < BPM_MIN:
        bpm *= 2
    while bpm > BPM_MAX:
        bpm /= 2

    return bpm
