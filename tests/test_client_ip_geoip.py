#!/usr/bin/env python3
#
# tests/test_client_ip_geoip.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""The job detail page's "requester" tile: client_ip persistence, the binding
to gillbates_geoip, and graceful degradation when no GeoLite2 database is
present (the default in this test environment)."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from app.routes import media
from app.utils import db, geoip
from app.utils.geoip import build_requester_info
from tests._support import IsolatedDbTestCase, WebAppTestCase


def patch_lookup(found: dict[str, object]):
    databases = MagicMock()
    databases.lookup.return_value = found
    return patch.object(geoip, "_databases", return_value=databases)


class InsertJobClientIpTests(IsolatedDbTestCase):
    def test_insert_job_persists_ipv4_client_ip(self) -> None:
        job_id = str(uuid.uuid4())
        db.insert_job(
            job_id,
            "https://example.com/video",
            "video",
            "max",
            "queued",
            client_ip="203.0.113.10",
        )

        job = db.get_job(job_id)

        assert job is not None
        self.assertEqual(job["client_ip"], "203.0.113.10")

    def test_insert_job_persists_ipv6_client_ip(self) -> None:
        job_id = str(uuid.uuid4())
        db.insert_job(
            job_id,
            "https://example.com/video",
            "video",
            "max",
            "queued",
            client_ip="2001:db8::1",
        )

        job = db.get_job(job_id)

        assert job is not None
        self.assertEqual(job["client_ip"], "2001:db8::1")

    def test_insert_job_leaves_client_ip_null_by_default(self) -> None:
        job_id = str(uuid.uuid4())
        db.insert_job(job_id, "https://example.com/video", "video", "max", "queued")

        job = db.get_job(job_id)

        assert job is not None
        self.assertIsNone(job["client_ip"])


class DatabaseBindingTests(IsolatedDbTestCase):
    def test_databases_live_under_the_data_dir(self) -> None:
        with patch.object(geoip, "get_data_dir", lambda: Path(self._tmp.name)):
            directory = geoip._databases().directory()

        self.assertEqual(directory, Path(self._tmp.name) / "geolite2")

    def test_the_auto_update_waits_longer_than_the_freshness_window(self) -> None:
        # Otherwise the package would skip the next run as still fresh.
        with (
            patch.object(geoip, "get_data_dir", lambda: Path(self._tmp.name)),
            patch.object(geoip.GeoIPDatabases, "auto_update", AsyncMock()) as auto_update,
        ):
            asyncio.run(geoip.auto_update_geoip_databases())
            check_interval_hours = geoip._databases().config.check_interval_hours

        interval_hours = auto_update.await_args.args[0]
        self.assertEqual(auto_update.await_args.kwargs, {"jitter": 0.0})
        self.assertLess(check_interval_hours, interval_hours)

    def test_cancelling_the_updater_closes_its_database_readers(self) -> None:
        databases = MagicMock()
        databases.auto_update = AsyncMock(side_effect=asyncio.CancelledError)
        with patch.object(geoip, "_databases", return_value=databases):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(geoip.auto_update_geoip_databases())
        databases.close.assert_called_once_with()


class BuildRequesterInfoTests(IsolatedDbTestCase):
    def test_returns_none_without_a_client_ip(self) -> None:
        self.assertIsNone(build_requester_info(None))
        self.assertIsNone(build_requester_info(""))

    def test_shows_the_ip_alone_when_geoip_has_no_data(self) -> None:
        with patch_lookup({}):
            info = build_requester_info("203.0.113.10")

        self.assertEqual(info, {"ip": "203.0.113.10"})

    def test_ipv6_is_rendered_in_compressed_form(self) -> None:
        with patch_lookup({}):
            info = build_requester_info("2001:0db8:0000:0000:0000:0000:0000:0001")

        assert info is not None
        self.assertEqual(info["ip"], "2001:db8::1")

    def test_geo_fields_are_included_when_present_and_omitted_when_missing(
        self,
    ) -> None:
        with patch_lookup(
            {
                "country": "DE",
                "city": "Berlin",
                "asn": 3320,
                "provider": "Deutsche Telekom",
            }
        ):
            info = build_requester_info("203.0.113.10")

        self.assertEqual(
            info,
            {
                "ip": "203.0.113.10",
                "country": "DE",
                "city": "Berlin",
                "asn": 3320,
                "as_org": "Deutsche Telekom",
            },
        )

        empty_geo = {"country": None, "city": None, "asn": None, "provider": None}
        with patch_lookup(empty_geo):
            info = build_requester_info("203.0.113.10")

        self.assertEqual(info, {"ip": "203.0.113.10"})

    def test_rejects_an_unparseable_client_ip(self) -> None:
        self.assertIsNone(build_requester_info("not-an-ip"))


class JobPageRequesterTileTests(WebAppTestCase):
    def setUp(self) -> None:
        super().setUp()
        # WebAppTestCase only runs init_api(); the job page also depends on
        # media.py's own module-level context (base_dir/templates).
        from app.main import BASE_DIR, templates

        media.init_media(BASE_DIR, templates)

    def _job(self, **kwargs: object) -> str:
        job_id = str(uuid.uuid4())
        db.insert_job(job_id, "https://example.com/video", "video", "max", "queued", **kwargs)
        return job_id

    def test_tile_is_omitted_when_no_client_ip_was_recorded(self) -> None:
        job_id = self._job()

        response = self.client.get(f"/job/{job_id}")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Requester", response.text)

    def test_tile_shows_the_ip_when_geoip_has_no_data(self) -> None:
        job_id = self._job(client_ip="203.0.113.10")

        with patch_lookup({}):
            response = self.client.get(f"/job/{job_id}")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Requester", response.text)
        self.assertIn("203.0.113.10", response.text)

    def test_tile_shows_ipv6_country_and_asn_when_geoip_resolves(self) -> None:
        job_id = self._job(client_ip="2001:db8::1")

        with patch_lookup(
            {
                "country": "DE",
                "city": "Berlin",
                "asn": 3320,
                "provider": "Deutsche Telekom",
            }
        ):
            response = self.client.get(f"/job/{job_id}")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Requester", response.text)
        self.assertIn("2001:db8::1", response.text)
        self.assertIn(
            'src="/flags/de.svg"',
            response.text,
        )
        self.assertIn("Berlin", response.text)
        self.assertIn("AS3320", response.text)

    def test_share_error_page_never_renders_a_requester_tile(self) -> None:
        # The public share view renders a dedicated template that carries no
        # job/requester context at all - confirm that contract directly
        # rather than just asserting an absence of the word "Requester".
        response = self.client.get("/share/does-not-exist")

        self.assertEqual(response.status_code, 404)
        self.assertNotIn("Requester", response.text)
        self.assertNotIn("client_ip", response.text)

    def test_flags_are_served_locally_without_a_session(self) -> None:
        response = self.client.get("/flags/de.svg")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "image/svg+xml")
        self.assertIn("max-age=", response.headers["cache-control"])
        self.assertIn(b"<svg", response.content)

    def test_unknown_or_invalid_flag_codes_are_not_found(self) -> None:
        for code in ("zz", "deu", "d1", "..%2Fde", "%2E%2E"):
            with self.subTest(code=code):
                self.assertEqual(self.client.get(f"/flags/{code}.svg").status_code, 404)

    def test_csp_allows_no_flag_cdn(self) -> None:
        from app.main import build_csp

        self.assertNotIn("jsdelivr.net", build_csp("test-nonce"))
