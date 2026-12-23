#!/usr/bin/env python3
#
# app/audio/hashing.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Final

__all__ = ["compute_audio_hash"]

_HASH_CHUNK_SIZE: Final[int] = 1024 * 1024


def compute_audio_hash(path: Path) -> str:
    """SHA-256 over the whole file, read in bounded chunks - a stable content
    cache key. Raises FileNotFoundError / OSError if the file can't be read.
    """
    if not path.is_file():
        raise FileNotFoundError(f"Cannot hash non-existent file: {path}")

    digest = hashlib.sha256()

    with path.open("rb") as fh:
        while chunk := fh.read(_HASH_CHUNK_SIZE):
            digest.update(chunk)

    return digest.hexdigest()
