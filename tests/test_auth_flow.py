#!/usr/bin/env python3
#
# tests/test_auth_flow.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""End-to-end cover for the enable-authentication flow.

Walks the path a fresh install actually takes: open, refuse to switch the login
on without an account, create the account, get bounced to /login, sign in.
"""

from unittest.mock import patch

from app.routes import auth
from app.utils import db
from tests._support import WebAppTestCase


class AuthFlowTests(WebAppTestCase):
    def _sign_in_as(self, username: str) -> None:
        """Attach a valid session cookie without going through the login form.

        The login route is guarded by the honeypot's minimum-dwell check,
        which would make this test sleep; the token minted here is the exact
        one the app would hand out after a successful sign-in.
        """
        from app.auth.session import SESSION_COOKIE, create_session

        self.client.cookies.set(SESSION_COOKIE, create_session(username))

    def test_fresh_install_needs_no_login(self):
        self.assertFalse(auth.is_authentication_enabled())
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('id="logoutBtn"', response.text)
        self.assertNotIn('id="logoutBtn"', self.client.get("/settings").text)

    def test_enabling_without_an_account_is_refused(self):
        response = self._post_settings({"enable_authentication": True})
        self.assertEqual(response.status_code, 400)
        self.assertIn("username and password", response.json()["detail"])
        # Nothing was persisted.
        self.assertFalse(db.get_settings()["enable_authentication"])

    def test_create_account_enables_auth_and_forces_sign_in(self):
        response = self._post_settings(
            {
                "admin_username": "alice",
                "admin_password": "correct-horse",
                "enable_authentication": True,
            }
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["redirect"], "/login")

        settings = db.get_settings(include_internal=True)
        self.assertTrue(settings["enable_authentication"])
        self.assertEqual(settings["admin_username"], "alice")
        self.assertTrue(settings["admin_password_hash"])

        # The dashboard is now gated.
        self.assertEqual(self.client.get("/").status_code, 303)

        # ...and the new credentials work.
        self.assertTrue(auth.verify_login("alice", "correct-horse"))
        self.assertFalse(auth.verify_login("alice", "wrong"))
        self._sign_in_as("alice")
        self.assertIn('id="logoutBtn"', self.client.get("/").text)

    def test_credentials_survive_disabling_auth(self):
        self._post_settings(
            {
                "admin_username": "alice",
                "admin_password": "correct-horse",
                "enable_authentication": True,
            }
        )
        # Enabling logged the caller out, so changing anything now needs a
        # session again.
        self._sign_in_as("alice")
        self.assertEqual(self._post_settings({"enable_authentication": False}).status_code, 200)

        settings = db.get_settings(include_internal=True)
        self.assertFalse(settings["enable_authentication"])
        # Kept on purpose: re-enabling must not require inventing a new account.
        self.assertEqual(settings["admin_username"], "alice")
        self.assertTrue(settings["admin_password_hash"])

        # With an account on file the toggle alone is enough to switch back on.
        response = self._post_settings({"enable_authentication": True})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(db.get_settings()["enable_authentication"])

    def test_cookie_issued_before_auth_off_on_cycle_stays_invalid(self):
        from app.auth.session import create_session, validate_session

        self._post_settings(
            {
                "admin_username": "alice",
                "admin_password": "correct-horse",
                "enable_authentication": True,
            }
        )
        old_token = create_session("alice")
        self.assertEqual(validate_session(old_token), "alice")

        self._sign_in_as("alice")
        self.assertEqual(self._post_settings({"enable_authentication": False}).status_code, 200)
        response = self._post_settings({"enable_authentication": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["redirect"], "/login")

        self.assertIsNone(validate_session(old_token))
        self.assertEqual(validate_session(create_session("alice")), "alice")

    def test_password_without_username_is_refused(self):
        response = self._post_settings({"admin_password": "correct-horse"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("Username", response.json()["detail"])

    def test_weak_password_is_refused(self):
        response = self._post_settings({"admin_username": "alice", "admin_password": "short"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("at least 8", response.json()["detail"])

    def test_logout_with_garbage_session_cookie_does_not_revoke_real_session(self):
        """A cookie that merely exists but does not validate must not bump
        session_version - otherwise anyone can force-logout the real admin by
        POSTing /logout with a made-up fetchly_session value (CSRF protection
        does not stop this, since it only blocks other origins).
        """
        from app.auth.session import create_session, validate_session

        self._post_settings(
            {
                "admin_username": "alice",
                "admin_password": "correct-horse",
                "enable_authentication": True,
            }
        )
        real_token = create_session("alice")
        self.assertEqual(validate_session(real_token), "alice")

        self.client.cookies.set("fetchly_session", "garbage-not-a-real-token")
        response = self.client.post("/logout", headers={"X-CSRF-Token": self._csrf()})
        self.assertEqual(response.status_code, 303)

        # The real admin's independently-issued session must still validate:
        # logout must not have bumped session_version.
        self.assertEqual(validate_session(real_token), "alice")


class LoginVersionBindingTests(WebAppTestCase):
    def _enable_auth(self) -> None:
        db.set_settings_and_bump_session_version(
            {
                "admin_username": "alice",
                "admin_password_hash": auth.hash_password("alice", "correct-horse"),
                "enable_authentication": "true",
            }
        )

        from app.auth.session import refresh_session_settings_cache

        refresh_session_settings_cache()

    def _change_password(self) -> int:
        from app.auth.session import refresh_session_settings_cache

        version = db.set_settings_and_bump_session_version(
            {"admin_password_hash": auth.hash_password("alice", "battery-staple")}
        )
        refresh_session_settings_cache(session_version_floor=version)
        return version

    def test_token_signed_with_the_verified_version_dies_on_password_change(self):
        from app.auth.session import create_session, validate_session

        self._enable_auth()
        verified = auth.verify_login_version("alice", "correct-horse")
        self.assertIsNotNone(verified)

        self._change_password()

        self.assertIsNone(validate_session(create_session("alice", session_version=verified)))
        self.assertIsNone(auth.verify_login_version("alice", "correct-horse"))

    def test_login_fails_when_the_password_changes_after_verification(self):
        from app.auth.session import SESSION_COOKIE

        self._enable_auth()
        real_verify = auth.verify_login_version

        def verify_then_change(username, password):
            verified = real_verify(username, password)
            self._change_password()
            return verified

        with (
            patch.object(auth, "verify_honeypot", return_value=auth.HoneypotOutcome.OK),
            patch.object(auth, "verify_login_version", side_effect=verify_then_change),
        ):
            response = self.client.post(
                "/login",
                json={"username": "alice", "password": "correct-horse"},
                headers={"X-CSRF-Token": self._csrf()},
            )

        self.assertEqual(response.status_code, 401)
        self.assertNotIn(SESSION_COOKIE, response.cookies)
