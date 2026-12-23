#!/usr/bin/env python3
#
# tests/test_auth_credentials.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""The database-backed admin account.

fetchly ships with authentication off and no credentials; there is no
environment variable that can inject an account. These tests pin the fresh
install state, the fail-closed behaviour when the account is missing, and the
salt-follows-username property of the stored hash.
"""

import os
import unittest
from unittest.mock import patch

from app.auth import session
from app.auth.credentials import normalize_admin_username, validate_admin_password
from app.auth.session import refresh_session_settings_cache
from app.routes import auth
from app.utils import db
from tests._support import IsolatedDbTestCase


class _IsolatedSettingsDb(IsolatedDbTestCase):
    """IsolatedDbTestCase plus the auth-module init this file's tests need."""

    def setUp(self):
        super().setUp()

        # _templates/_SECRET_KEY are module globals (see auth.init_auth), so
        # overwriting them here without restoring leaks into every later test
        # in the same pytest process that needs the real ones - including
        # anything that renders /login through auth.py's own templates.
        original_templates, original_secret_key = auth._templates, auth._SECRET_KEY
        self.addCleanup(auth.init_auth, original_templates, original_secret_key)
        auth.init_auth(object(), "test-auth-credentials-secret")
        # auth.is_authentication_enabled() reads the session-settings cache
        # rather than sqlite directly (see app/auth/session.py); pick up this
        # test's fresh database instead of whatever a previous test left
        # cached.
        refresh_session_settings_cache()
        self.addCleanup(refresh_session_settings_cache)

    def _store_account(self, username: str, password: str) -> None:
        db.set_settings(
            {
                "admin_username": username,
                "admin_password_hash": auth.hash_password(username, password),
            },
            allow_internal=True,
        )

    def _set_authentication_enabled(self, enabled: bool) -> None:
        """Update the setting and the cache auth.is_authentication_enabled() reads."""
        db.set_settings({"enable_authentication": enabled})
        refresh_session_settings_cache()


class FreshInstallTests(_IsolatedSettingsDb):
    def test_authentication_is_off_and_no_account_exists(self):
        settings = db.get_settings(include_internal=True)
        self.assertFalse(settings["enable_authentication"])
        self.assertEqual(settings["admin_username"], "")
        self.assertEqual(settings.get("admin_password_hash", ""), "")
        self.assertFalse(auth.has_admin_credentials())
        self.assertFalse(auth.is_authentication_enabled())

    def test_login_fails_closed_without_an_account(self):
        # Even with the flag forced on, an empty account must not authenticate.
        self._set_authentication_enabled(True)
        with self.assertLogs(auth.logger, level="ERROR"):
            self.assertFalse(auth.verify_login("admin", "whatever"))


class VerifyLoginTests(_IsolatedSettingsDb):
    def setUp(self):
        super().setUp()
        self._store_account("alice", "correct-horse")
        self._set_authentication_enabled(True)

    def test_correct_credentials_accepted(self):
        self.assertTrue(auth.verify_login("alice", "correct-horse"))

    def test_wrong_password_rejected(self):
        self.assertFalse(auth.verify_login("alice", "correct-horser"))

    def test_wrong_username_rejected(self):
        self.assertFalse(auth.verify_login("bob", "correct-horse"))

    def test_non_ascii_username_is_rejected_not_raised(self):
        # hmac.compare_digest() refuses non-ASCII str operands; comparing the
        # UTF-8 bytes keeps a junk username a failed login instead of a 500.
        self.assertFalse(auth.verify_login("bäcker", "correct-horse"))
        self.assertFalse(auth.verify_login("アリス", "correct-horse"))

    def test_hash_is_salted_per_username(self):
        # The PBKDF2 salt is derived from the username, so the same password
        # under a different name must not produce the same hash - otherwise a
        # rename would silently keep the old credential valid.
        self.assertNotEqual(
            auth.hash_password("alice", "correct-horse"),
            auth.hash_password("bob", "correct-horse"),
        )

    def test_rename_requires_rehash(self):
        self._store_account("bob", "correct-horse")
        self.assertTrue(auth.verify_login("bob", "correct-horse"))
        self.assertFalse(auth.verify_login("alice", "correct-horse"))


class LocalUserTests(_IsolatedSettingsDb):
    def test_local_principal_while_authentication_is_off(self):
        request = type("R", (), {"cookies": {}})()
        self.assertEqual(auth.current_user(request), auth.LOCAL_USER)

    def test_no_session_means_no_user_once_enabled(self):
        self._store_account("alice", "correct-horse")
        self._set_authentication_enabled(True)
        request = type("R", (), {"cookies": {}})()
        self.assertIsNone(auth.current_user(request))


class SecureCookieResolutionTests(unittest.TestCase):
    def test_https_proxy_override_marks_cookies_secure_for_http_upstreams(self):
        request = type("R", (), {"url": type("U", (), {"scheme": "http"})()})()
        with patch.dict(os.environ, {"FETCHLY_BEHIND_HTTPS": "1"}):
            self.assertTrue(session.resolve_cookie_secure(request))

    def test_plain_http_without_proxy_override_keeps_cookies_non_secure(self):
        request = type("R", (), {"url": type("U", (), {"scheme": "http"})()})()
        with patch.dict(os.environ, {"FETCHLY_BEHIND_HTTPS": ""}):
            self.assertFalse(session.resolve_cookie_secure(request))


class CredentialValidationTests(unittest.TestCase):
    def test_username_rules(self):
        self.assertEqual(normalize_admin_username("  admin "), "admin")
        self.assertEqual(normalize_admin_username(""), "")
        self.assertEqual(normalize_admin_username(None), "")
        for bad in (
            "has space",
            "colon:name",
            "a" * 65,
            "sla/sh",
            "bäcker",
            "digit1",
            "dot.name",
            "at@name",
        ):
            with self.assertRaises(ValueError):
                normalize_admin_username(bad)

    def test_username_never_contains_the_session_delimiter(self):
        # app/auth/session.py packs the username into a colon-delimited token.
        with self.assertRaises(ValueError):
            normalize_admin_username("user:name")

    def test_password_rules(self):
        self.assertEqual(validate_admin_password("12345678"), "12345678")
        # Surrounding whitespace is part of the password, not noise to trim.
        self.assertEqual(validate_admin_password("  spaced  "), "  spaced  ")
        for bad in ("", "short", "x" * 1025):
            with self.assertRaises(ValueError):
                validate_admin_password(bad)


if __name__ == "__main__":
    unittest.main()
