#!/usr/bin/env python3
#
# app/routes/__init__.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Route modules for the Fetchly application."""

from __future__ import annotations

from .api import router as api_router
from .auth import router as auth_router
from .cookies import router as cookies_router
from .events import router as events_router
from .lalal import router as lalal_router
from .media import router as media_router
from .share import router as share_router
from .trim import router as trim_router

__all__ = [
    "api_router",
    "auth_router",
    "cookies_router",
    "events_router",
    "lalal_router",
    "media_router",
    "share_router",
    "trim_router",
]
