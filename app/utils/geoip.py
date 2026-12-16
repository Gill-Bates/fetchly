#!/usr/bin/env python3
#
# app/utils/geoip.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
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
from typing import Final, Required, TypedDict

from gillbates_geoip import GeoIPConfig, GeoIPDatabases, LogSink

from .fs import get_data_dir

__all__ = [
    "REFRESH_INTERVAL_SECONDS",
    "IPInfo",
    "RequesterInfo",
    "build_requester_info",
    "ensure_geoip_databases_async",
    "lookup_ip",
]

# The P3TERX mirror refreshes its GeoLite2 build roughly daily; there is no
# point checking more often than that.
REFRESH_INTERVAL_SECONDS: Final = 86_400
_GEOIP_SUBDIR = "geolite2"
# Below the daemon's interval, so its next run is never skipped as still fresh.
_CHECK_INTERVAL_HOURS = REFRESH_INTERVAL_SECONDS / 3600 - 1
# Deadline for one whole download; the City database is about 60 MB.
_DOWNLOAD_TIMEOUT_SECONDS = 600.0


class IPInfo(TypedDict, total=False):
    country: str | None
    city: str | None
    asn: int | None
    as_org: str | None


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


def lookup_ip(ip: str) -> IPInfo | None:
    """Resolve *ip* to country/city/ASN, or None if unresolvable.

    Returns None for non-global addresses, when neither database is present,
    or when the address has no record in either one.
    """
    info = _databases().lookup(ip)
    result = IPInfo(
        country=info.get("country"),
        city=info.get("city"),
        asn=info.get("asn"),
        as_org=info.get("provider"),
    )
    return result if any(value is not None for value in result.values()) else None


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
    geo = lookup_ip(display_ip)
    if geo:
        if geo.get("country"):
            info["country"] = geo["country"]
        if geo.get("city"):
            info["city"] = geo["city"]
        if geo.get("asn"):
            info["asn"] = geo["asn"]
        if geo.get("as_org"):
            info["as_org"] = geo["as_org"]
    return info


async def ensure_geoip_databases_async() -> dict[str, bool]:
    """Download or refresh the databases off the event loop.

    Raises:
        gillbates_geoip.GeoIPUnavailableError: A database has never been available.
    """
    databases = _databases()
    directory = databases.directory()
    directory.chmod(0o700)
    return await databases.ensure_async()
