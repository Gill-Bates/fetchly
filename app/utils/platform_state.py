#!/usr/bin/env python3
#
# app/utils/platform_state.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Which registered platforms the administrator has switched off."""

from __future__ import annotations

from .db import get_settings
from .platform import detect_platform
from .platform_registry import PLATFORMS, Platform, get_platform


def disabled_platform_ids() -> frozenset[str]:
    """Return the identifiers of the switched-off platforms."""
    return frozenset(filter(None, get_settings()["disabled_platforms"].split(",")))


def enabled_platforms(disabled: frozenset[str]) -> tuple[Platform, ...]:
    return tuple(p for p in PLATFORMS if p.id not in disabled)


def disabled_platform_message(url: str) -> str | None:
    """Return the rejection text when the URL's platform is switched off."""
    platform = get_platform(detect_platform(url))
    if platform is None or platform.id not in disabled_platform_ids():
        return None
    return f"{platform.name} is disabled. Enable it under Settings, Integrations."
