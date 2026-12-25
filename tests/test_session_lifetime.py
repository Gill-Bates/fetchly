#!/usr/bin/env python3
#
# tests/test_session_lifetime.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Cover for the absolute session lifetime (session_max_days).

The setting is the only session deadline: it is counted from login, is never
extended (there is no renewal), and the cookie's Max-Age has to expire with it.
"""

import base64
import hashlib
import hmac
import json
import os
import sqlite3
from unittest.mock import patch

from fastapi import Request, Response
from itsdangerous import URLSafeSerializer

from app.auth import session
from app.utils import db
from tests._support import IsolatedDbTestCase, WebAppTestCase


class SessionLifetimeTests(IsolatedDbTestCase):
    def setUp(self) -> None:
        super().setUp()
        session.refresh_session_settings_cache()
        self.addCleanup(session.refresh_session_settings_cache)

    def _set_days(self, days: int) -> None:
        db.set_settings({"session_max_days": days})
        session.refresh_session_settings_cache()

    def test_default_is_seven_days(self):
        self.assertEqual(db.get_settings()["session_max_days"], 7)
        self.assertEqual(session._get_max_lifetime_seconds(), 7 * 24 * 60 * 60)

    def test_values_outside_one_through_seven_days_are_rejected(self):
        for rejected in (0, 8, 30):
            with self.subTest(days=rejected), self.assertRaises(ValueError):
                db.set_settings({"session_max_days": rejected})
        self.assertEqual(db.get_settings()["session_max_days"], 7)

    def test_lifetime_falls_back_when_the_cached_value_is_unusable(self):
        session._SESSION_SETTINGS_CACHE["session_max_days"] = "not-a-number"
        self.assertEqual(session._get_max_lifetime_seconds(), 7 * 24 * 60 * 60)

    def test_token_is_valid_within_the_configured_lifetime(self):
        self._set_days(7)
        token = session.create_session("alice")
        self.assertEqual(session.validate_session(token), "alice")

    def test_token_is_invalid_once_the_lifetime_elapsed(self):
        self._set_days(1)
        token = session.create_session("alice")
        parsed = session.parse_session(token)
        assert parsed is not None
        just_past = parsed.issued_at + 24 * 60 * 60

        self.assertTrue(session._is_session_expired(parsed, just_past))
        self.assertFalse(session._is_session_expired(parsed, just_past - 1))

    def test_cookie_max_age_expires_with_the_session(self):
        self._set_days(2)
        token = session.create_session("alice")
        parsed = session.parse_session(token)
        assert parsed is not None

        max_age = session._get_cookie_max_age(token)
        self.assertLessEqual(max_age, 2 * 24 * 60 * 60)
        self.assertGreater(max_age, 2 * 24 * 60 * 60 - 5)
        self.assertLessEqual(parsed.issued_at + max_age, parsed.issued_at + 2 * 24 * 60 * 60)


class SessionLifetimeRouteTests(WebAppTestCase):
    """Cover the actual server-side effect: a request with an expired

    session cookie is treated as unauthenticated end to end, through
    require_user()/require_html_auth() - not just at the auth/session.py unit
    level.
    """

    def setUp(self) -> None:
        super().setUp()
        db.set_settings({"enable_authentication": True, "admin_username": "alice"})
        db.set_settings({"admin_password_hash": "irrelevant-for-this-test"}, allow_internal=True)
        session.refresh_session_settings_cache()

    def _cookie_for_age(self, age_seconds: int) -> str:
        """A session token that looks like it was issued ``age_seconds`` ago."""
        with patch.object(session, "time", return_value=session.time() - age_seconds):
            return session.create_session("alice")

    def test_html_page_redirects_to_login_once_the_session_expired(self):
        db.set_settings({"session_max_days": 1})
        session.refresh_session_settings_cache()

        self.client.cookies.set(session.SESSION_COOKIE, self._cookie_for_age(24 * 60 * 60))
        response = self.client.get("/")

        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "/login")

    def test_html_page_stays_authenticated_just_before_expiry(self):
        db.set_settings({"session_max_days": 1})
        session.refresh_session_settings_cache()

        self.client.cookies.set(session.SESSION_COOKIE, self._cookie_for_age(24 * 60 * 60 - 5))
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)

    def test_json_endpoint_returns_401_once_the_session_expired(self):
        db.set_settings({"session_max_days": 1})
        session.refresh_session_settings_cache()

        self.client.cookies.set(session.SESSION_COOKIE, self._cookie_for_age(24 * 60 * 60))
        response = self.client.get("/api/jobs")

        self.assertEqual(response.status_code, 401)

    def test_logout_revokes_a_copied_session_cookie(self):
        """A cookie copied before logout must stop working after it - tokens

        are stateless, so this is only true if logout bumps session_version.
        """
        token = session.create_session("alice")
        copied_client_cookies = self.client.cookies

        self.client.cookies.set(session.SESSION_COOKIE, token)
        self.assertEqual(self.client.get("/api/jobs").status_code, 200)

        response = self.client.post(
            "/logout",
            headers={"X-CSRF-Token": self._csrf()},
        )
        self.assertEqual(response.status_code, 303)

        # Simulate the "copied cookie" by validating the original token
        # directly, bypassing the client's own (now-cleared) cookie jar.
        self.assertIsNone(session.validate_session(token))

        copied_client_cookies.set(session.SESSION_COOKIE, token)
        self.assertEqual(self.client.get("/api/jobs").status_code, 401)

    def test_logout_with_a_garbage_session_cookie_does_not_revoke_the_real_session(
        self,
    ):
        """S1 regression: an anonymous visitor must not be able to force-logout

        the admin by POSTing /logout with a garbage fetchly_session cookie.
        Bumping session_version is global (fetchly is single-admin), so
        accepting any merely-present cookie value here - without checking its
        signature/expiry/version - would let anyone with their own CSRF pair
        invalidate every real session on demand.
        """
        real_token = session.create_session("alice")

        # Simulate a second, unauthenticated caller on the shared test
        # client: its own CSRF pair, but a garbage session cookie rather than
        # a copy of the real one. A second TestClient(app) here would skip
        # WebAppTestCase.setUp()'s init_api(templates) call, making this test
        # pass or fail depending on whether an earlier test in the run
        # already initialized that module-level state.
        self.client.get("/login")
        csrf_token = self.client.cookies.get("fetchly_csrf")
        assert csrf_token
        self.client.cookies.set(session.SESSION_COOKIE, "not-a-real-session-token")

        response = self.client.post("/logout", headers={"X-CSRF-Token": csrf_token})
        self.assertEqual(response.status_code, 303)

        # The real session must still validate - the garbage cookie on the
        # attacker's request must not have bumped session_version.
        self.assertEqual(session.validate_session(real_token), "alice")


class SessionSerializationTests(IsolatedDbTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.serializer = URLSafeSerializer(
            os.environ["FETCHLY_SECRET_KEY"],
            salt="fetchly-session",
            serializer=json,
            signer_kwargs={"digest_method": hashlib.sha256},
        )
        self.payload = {"username": "alice", "issued_at": 1000, "nonce": "random-nonce", "session_version": 0}

    def test_public_serializer_roundtrip_preserves_exact_username_and_issue_time(self):
        for username in ("alice", " Alice ", "colon:name", "bäcker", "アリス"):
            with self.subTest(username=username), patch.object(session, "time", return_value=1000):
                token = session.create_session(username)
                payload = self.serializer.loads(token)
                self.assertEqual(payload["username"], username)
                self.assertEqual(payload["issued_at"], 1000)
                self.assertEqual(payload["session_version"], 0)
                self.assertTrue(payload["nonce"])
                self.assertEqual(session.validate_session(token), username)
                self.assertNotEqual(token, session.create_session(username))

    def test_invalid_creation_arguments_are_not_coerced(self):
        for username in (None, "", 123):
            with self.subTest(username=username), self.assertRaises(ValueError):
                session.create_session(username)
        for version in (-1, "0", True, 1.0):
            with self.subTest(version=version), self.assertRaises(ValueError):
                session.create_session("alice", session_version=version)

    def test_tampering_cannot_change_any_signed_field(self):
        with patch.object(session, "time", return_value=1000):
            token = session.create_session("alice")
            original = self.serializer.loads(token)
            for key, value in (("username", "mallory"), ("issued_at", 999), ("nonce", "other"), ("session_version", 1)):
                with self.subTest(field=key):
                    changed = self.serializer.dumps({**original, key: value})
                    forged = changed.rsplit(".", 1)[0] + "." + token.rsplit(".", 1)[1]
                    self.assertIsNone(session.validate_session(forged))
            self.assertIsNone(session.validate_session(token[:-1] + "!"))

    def test_wrong_key_or_signing_context_is_rejected(self):
        for key, salt in (("a-different-secret-key", "fetchly-session"), (os.environ["FETCHLY_SECRET_KEY"], "other")):
            with self.subTest(salt=salt):
                serializer = URLSafeSerializer(
                    key, salt=salt, serializer=json, signer_kwargs={"digest_method": hashlib.sha256}
                )
                self.assertIsNone(session.parse_session(serializer.dumps(self.payload)))
        default_digest = URLSafeSerializer(os.environ["FETCHLY_SECRET_KEY"], salt="fetchly-session", serializer=json)
        self.assertIsNone(session.parse_session(default_digest.dumps(self.payload)))

    def test_legacy_colon_token_is_rejected_even_with_a_valid_old_signature(self):
        payload = "alice:1000:random-nonce:0"
        signature = hmac.digest(os.environ["FETCHLY_SECRET_KEY"].encode(), payload.encode(), "sha256").hex()
        token = base64.urlsafe_b64encode(f"{payload}:{signature}".encode()).decode().rstrip("=")
        with patch.object(session, "time", return_value=1000):
            self.assertIsNone(session.parse_session(token))
            self.assertIsNone(session.validate_session(token))

    def test_malformed_signed_payloads_are_rejected_without_coercion(self):
        invalid = [None, [], "alice", {}, {**self.payload, "extra": 1}]
        invalid.extend(
            {key: value for key, value in self.payload.items() if key != omitted} for omitted in self.payload
        )
        for key in ("username", "nonce"):
            invalid.extend({**self.payload, key: value} for value in (None, "", 1, True, []))
        for key in ("issued_at", "session_version"):
            invalid.extend(
                {**self.payload, key: value} for value in (None, -1, "0", True, 1.0, float("nan"), float("inf"))
            )
        for payload in invalid:
            with self.subTest(payload=payload):
                self.assertIsNone(session.parse_session(self.serializer.dumps(payload)))

    def test_malformed_cookie_inputs_fail_closed(self):
        for token in (None, "", "garbage", "☃", "a.b", "...", 1, b"token", "\ud800"):
            with self.subTest(token=repr(token)):
                self.assertIsNone(session.validate_session(token))

    def test_absolute_expiry_and_future_issuance_use_the_original_issue_time(self):
        db.set_settings({"session_max_days": 1})
        session.refresh_session_settings_cache()
        with patch.object(session, "time", return_value=1000):
            token = session.create_session("alice")
        deadline = 1000 + 24 * 60 * 60
        boundaries = ((999, None), (1000, "alice"), (deadline - 1, "alice"), (deadline, None), (deadline + 1, None))
        for now, expected in boundaries:
            with self.subTest(now=now), patch.object(session, "time", return_value=now):
                self.assertEqual(session.validate_session(token), expected)

    def test_setting_a_cookie_cannot_extend_the_absolute_deadline(self):
        db.set_settings({"session_max_days": 1})
        session.refresh_session_settings_cache()
        with patch.object(session, "time", return_value=1000):
            token = session.create_session("alice")
        request = Request(
            {"type": "http", "scheme": "https", "server": ("testserver", 443), "path": "/", "headers": []}
        )
        with patch.object(session, "time", return_value=1100):
            response = Response()
            session.set_session_cookie(response, token, request)
            cookie = response.headers["set-cookie"]
            self.assertIn("Max-Age=86300", cookie)
            for attribute in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
                self.assertIn(attribute, cookie)
        for now in (999, 87400):
            with self.subTest(now=now), patch.object(session, "time", return_value=now), self.assertRaises(ValueError):
                session.set_session_cookie(Response(), token, request)


class SessionRefreshRaceTests(IsolatedDbTestCase):
    def test_stale_refresh_cannot_resurrect_a_revoked_version(self):
        session.refresh_session_settings_cache()
        token = session.create_session("alice")
        self.assertEqual(session.validate_session(token), "alice")

        real_get_settings = session.get_settings
        calls = []

        def stale_read(**kwargs):
            calls.append(kwargs)
            snapshot = real_get_settings(**kwargs)
            if len(calls) == 1:
                # The revocation lands after the periodic refresh already read.
                session.invalidate_current_session("alice")
            return snapshot

        with patch.object(session, "get_settings", side_effect=stale_read):
            session.refresh_session_settings_cache()

        self.assertEqual(session._get_session_version(), 1)
        self.assertIsNone(session.validate_session(token))


class SessionRefreshOrderingTests(IsolatedDbTestCase):
    def test_stale_invalid_read_cannot_replace_a_newer_valid_snapshot(self):
        newer = {"session_version": 3, "session_max_days": 2, "enable_authentication": False}
        reads = 0

        def invalid_read_finishes_last(**kwargs):
            nonlocal reads
            reads += 1
            if reads == 1:
                session.refresh_session_settings_cache()
                raise db.InvalidAuthenticationStateError("invalid authentication mode")
            return newer

        with patch.object(session, "get_settings", side_effect=invalid_read_finishes_last):
            session.refresh_session_settings_cache()

        self.assertFalse(session.get_cached_authentication_enabled())
        self.assertEqual(session._get_max_lifetime_seconds(), 2 * 24 * 60 * 60)
        self.assertEqual(session._get_session_version(), 3)
        self.assertEqual(session.validate_session(session.create_session("alice")), "alice")
        self.assertIsNone(session.validate_session(session.create_session("alice", session_version=2)))
        self.assertEqual(reads, 3)

    def test_exhausted_invalid_reads_preserve_newer_state_and_apply_the_version_floor(self):
        newer = {"session_version": 3, "session_max_days": 2, "enable_authentication": False}

        for floor in (None, 7):
            with (
                self.subTest(floor=floor),
                patch.object(session, "_SESSION_SETTINGS_CACHE", dict(session._SESSION_SETTINGS_DEFAULTS)),
            ):

                def always_overtaken(**kwargs):
                    with patch.object(session, "get_settings", return_value=newer):
                        session.refresh_session_settings_cache()
                    raise db.InvalidAuthenticationStateError("invalid authentication mode")

                with patch.object(session, "get_settings", side_effect=always_overtaken) as read:
                    session.refresh_session_settings_cache(session_version_floor=floor)

                self.assertFalse(session.get_cached_authentication_enabled())
                self.assertEqual(session._get_max_lifetime_seconds(), 2 * 24 * 60 * 60)
                self.assertEqual(session._get_session_version(), max(3, floor or 0))
                self.assertEqual(session.validate_session(session.create_session("alice")), "alice")
                self.assertIsNone(session.validate_session(session.create_session("alice", session_version=2)))
                self.assertEqual(read.call_count, session._REFRESH_ATTEMPTS)

    def test_current_invalid_read_denies_sessions_until_a_valid_refresh(self):
        token = session.create_session("alice")
        with (
            patch.object(session, "get_settings", side_effect=db.InvalidAuthenticationStateError("invalid mode")),
            self.assertLogs(session.logger, "ERROR"),
        ):
            session.refresh_session_settings_cache()

        self.assertTrue(session.get_cached_authentication_enabled())
        self.assertIsNone(session.validate_session(token))
        with patch.object(
            session,
            "get_settings",
            return_value={"session_version": 0, "session_max_days": 2, "enable_authentication": False},
        ):
            session.refresh_session_settings_cache()
        self.assertFalse(session.get_cached_authentication_enabled())
        self.assertEqual(session.validate_session(token), "alice")

    def test_successful_refresh_preserves_a_floor_after_a_failed_read(self):
        with (
            patch.object(session, "_SESSION_SETTINGS_CACHE", dict(session._SESSION_SETTINGS_DEFAULTS)),
            patch.object(session, "get_settings", side_effect=sqlite3.OperationalError("read failed")),
            self.assertLogs(session.logger, "WARNING"),
        ):
            session.refresh_session_settings_cache(session_version_floor=5)
            revoked = session.create_session("alice", session_version=4)
            with patch.object(
                session,
                "get_settings",
                return_value={"session_version": 4, "session_max_days": 2, "enable_authentication": False},
            ):
                session.refresh_session_settings_cache()
            self.assertEqual(session._get_session_version(), 5)
            self.assertIsNone(session.validate_session(revoked))
            self.assertEqual(session._get_max_lifetime_seconds(), 2 * 24 * 60 * 60)
            self.assertFalse(session.get_cached_authentication_enabled())

    def test_older_refresh_finishing_last_keeps_the_newer_snapshot(self):
        session.refresh_session_settings_cache()
        real_get_settings = session.get_settings
        calls = []

        def older_read_finishes_last(**kwargs):
            calls.append(kwargs)
            snapshot = real_get_settings(**kwargs)
            if len(calls) == 1:
                # Newer refresh runs to completion while the older one is still in flight.
                db.set_settings({"enable_authentication": "false"})
                session.refresh_session_settings_cache()
            return snapshot

        with patch.object(session, "get_settings", side_effect=older_read_finishes_last):
            session.refresh_session_settings_cache()

        self.assertFalse(session.get_cached_authentication_enabled())

    def test_exhausted_retries_never_lower_the_published_version(self):
        version = db.set_settings_and_bump_session_version({})
        session.refresh_session_settings_cache(session_version_floor=version)
        real_get_settings = session.get_settings

        def always_racing(**kwargs):
            snapshot = real_get_settings(**kwargs)
            with session._SESSION_SETTINGS_LOCK:
                session._SESSION_SETTINGS_CACHE["session_version"] = version + 1
                session._CACHE_GENERATION += 1
            return {**snapshot, "session_version": 0}

        with patch.object(session, "get_settings", side_effect=always_racing):
            session.refresh_session_settings_cache()

        self.assertGreaterEqual(session._get_session_version(), version + 1)

    def test_fresh_refresh_is_not_lost_to_an_older_publish(self):
        session.refresh_session_settings_cache()
        db.set_settings({"enable_authentication": "false"})
        real_get_settings = session.get_settings
        calls = []

        def stale_publish_lands_first(**kwargs):
            calls.append(kwargs)
            snapshot = real_get_settings(**kwargs)
            if len(calls) == 1:
                # An older periodic refresh publishes its pre-write snapshot first.
                with session._SESSION_SETTINGS_LOCK:
                    session._SESSION_SETTINGS_CACHE["enable_authentication"] = True
                    session._CACHE_GENERATION += 1
            return snapshot

        with patch.object(session, "get_settings", side_effect=stale_publish_lands_first):
            session.refresh_session_settings_cache()

        self.assertFalse(session.get_cached_authentication_enabled())

    def test_exhausted_retries_never_overwrite_newer_fields_with_a_stale_snapshot(self):
        session.refresh_session_settings_cache()
        real_get_settings = session.get_settings

        def always_overtaken(**kwargs):
            snapshot = real_get_settings(**kwargs)
            # A newer publish (auth re-enabled) lands after every read.
            with session._SESSION_SETTINGS_LOCK:
                session._SESSION_SETTINGS_CACHE["enable_authentication"] = True
                session._SESSION_SETTINGS_CACHE["session_version"] = 3
                session._CACHE_GENERATION += 1
            return {**snapshot, "enable_authentication": False, "session_version": 0}

        with patch.object(session, "get_settings", side_effect=always_overtaken):
            session.refresh_session_settings_cache()

        self.assertTrue(session.get_cached_authentication_enabled())
        self.assertGreaterEqual(session._get_session_version(), 3)

    def test_exhausted_floored_refresh_still_raises_the_version_and_keeps_newer_fields(self):
        session.refresh_session_settings_cache()
        real_get_settings = session.get_settings

        def always_overtaken(**kwargs):
            snapshot = real_get_settings(**kwargs)
            with session._SESSION_SETTINGS_LOCK:
                session._SESSION_SETTINGS_CACHE["enable_authentication"] = True
                session._CACHE_GENERATION += 1
            return {**snapshot, "enable_authentication": False}

        with patch.object(session, "get_settings", side_effect=always_overtaken):
            session.refresh_session_settings_cache(session_version_floor=7)

        self.assertTrue(session.get_cached_authentication_enabled())
        self.assertGreaterEqual(session._get_session_version(), 7)
