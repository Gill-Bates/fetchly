#!/usr/bin/env python3
#
# app/utils/geoip.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""MaxMind GeoLite2 data for the job detail page's "requester" tile.

Download, verification and lookups come from ``gillbates_geoip``; this module binds
them to ``DATA_DIR/geolite2`` and shapes the tile. ``jobs.client_ip`` is resolved at
render time, so the answer always reflects the current databases.

The default mirror publishes no checksum, so a download is verified by parsing only.
That is acceptable because the result is display-only; no access decision uses it.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from ipaddress import ip_address
from pathlib import Path
from typing import Any, Final, Required, TypedDict

from gillbates_geoip import GeoIPConfig, GeoIPDatabases, LogSink

from .fs import get_data_dir

__all__ = [
    "REFRESH_INTERVAL_SECONDS",
    "RequesterInfo",
    "auto_update_geoip_databases",
    "build_requester_info",
    "resolve_server_location",
]

# The P3TERX mirror refreshes its GeoLite2 build roughly daily; there is no
# point checking more often than that.
REFRESH_INTERVAL_SECONDS: Final = 86_400
_GEOIP_SUBDIR = "geolite2"
# Below the update interval, so the next run is never skipped as still fresh.
_CHECK_INTERVAL_HOURS = REFRESH_INTERVAL_SECONDS / 3600 - 1
# Deadline for one whole download; the City database is about 60 MB.
_DOWNLOAD_TIMEOUT_SECONDS = 600.0
_SERVER_DNS_TIMEOUT_SECONDS = 3.0


class RequesterInfo(TypedDict, total=False):
    ip: Required[str]
    country: str
    city: str
    asn: int
    as_org: str


@lru_cache(maxsize=1)
def _databases_in(directory: Path) -> GeoIPDatabases:
    log = logging.getLogger("fetchly.geoip")
    return GeoIPDatabases(
        GeoIPConfig(
            directory=directory,
            allowed_hosts=frozenset({"github.com", "raw.githubusercontent.com"}),
            user_agent="fetchly",
            check_interval_hours=_CHECK_INTERVAL_HOURS,
            download_timeout=_DOWNLOAD_TIMEOUT_SECONDS,
        ),
        log=LogSink(debug=log.debug, info=log.info, warning=log.warning, error=log.error),
    )


def _databases() -> GeoIPDatabases:
    return _databases_in(get_data_dir() / _GEOIP_SUBDIR)


def build_requester_info(client_ip: str | None) -> RequesterInfo | None:
    """Build the "requester" tile data for a job, or None to omit it.

    Shared by the job detail page (app/routes/media.py) and the single-job
    API endpoint (app/routes/api.py) - never the bulk job list or the public
    share view. IP is displayed in its normalized/compressed form (works for
    both IPv4 and IPv6); country/city/ASN are resolved fresh on every call
    rather than persisted, so an omission here (private address, no GeoIP
    database yet, no match) never surfaces as an error - the affected piece
    is simply left out.
    """
    if not client_ip:
        return None
    try:
        display_ip = str(ip_address(client_ip.strip()))
    except ValueError:
        return None

    info: RequesterInfo = {"ip": display_ip}
    geo = _databases().lookup(display_ip)
    if country := geo.get("country"):
        info["country"] = country
    if city := geo.get("city"):
        info["city"] = city
    if asn := geo.get("asn"):
        info["asn"] = asn
    if provider := geo.get("provider"):
        info["as_org"] = provider
    return info


def resolve_server_location(url: str) -> dict[str, Any] | None:
    """Blocking: country, city and network of a speedtest server URL."""
    server = _databases().lookup_server_from_url(url, timeout=_SERVER_DNS_TIMEOUT_SECONDS)
    return dict(server) if server else None


async def auto_update_geoip_databases() -> None:
    """Refresh the databases now and then daily until cancelled; failures are logged and retried."""
    databases = _databases()
    databases.directory().chmod(0o700)
    # No jitter: a shortened interval would be skipped as still fresh.
    try:
        await databases.auto_update(REFRESH_INTERVAL_SECONDS / 3600, jitter=0.0)
    finally:
        databases.close()
