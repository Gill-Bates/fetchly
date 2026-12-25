#!/usr/bin/env python3
#
# tests/test_lalal_policy.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import unittest

from app.integrations.lalal.policy import (
    LALAL_MAX_DURATION_MINUTES,
    LALAL_MAX_DURATION_SECONDS,
    LALAL_MINUTES_UNKNOWN,
    max_result_download_bytes,
    minutes_from_setting,
    minutes_to_setting,
)
from app.utils import db
from tests._support import IsolatedDbTestCase


class LalalPolicyTests(unittest.TestCase):
    def test_minute_label_is_derived_from_seconds_limit(self) -> None:
        self.assertEqual(LALAL_MAX_DURATION_SECONDS, 600)
        self.assertEqual(LALAL_MAX_DURATION_MINUTES, LALAL_MAX_DURATION_SECONDS // 60)

    def test_zero_minutes_is_a_real_balance_not_unknown(self) -> None:
        for value in (0, 0.0, "0"):
            with self.subTest(value=value):
                self.assertEqual(minutes_from_setting(value), 0.0)
        self.assertEqual(minutes_from_setting(minutes_to_setting(0.0)), 0.0)

    def test_unknown_sentinel_and_missing_values_stay_unknown(self) -> None:
        for value in (
            None,
            LALAL_MINUTES_UNKNOWN,
            -1.0,
            -0.5,
            True,
            False,
            "corrupt",
            "",
            [],
            {},
            float("nan"),
            float("inf"),
            float("-inf"),
            "Infinity",
            10**1000,
        ):
            with self.subTest(value=value):
                self.assertIsNone(minutes_from_setting(value))
        self.assertEqual(minutes_to_setting(None), LALAL_MINUTES_UNKNOWN)
        self.assertEqual(minutes_from_setting(12.5), 12.5)


class LalalDownloadLimitTests(IsolatedDbTestCase):
    def test_corrupt_stored_limits_use_the_typed_database_default(self):
        for value in ("corrupt", "Infinity", "true", "0", "101"):
            with self.subTest(value=value):
                with db.get_db() as connection:
                    connection.execute(
                        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                        ("lalal_max_download_gib", value),
                    )
                    connection.commit()
                with self.assertLogs(db.logger, "WARNING"):
                    self.assertEqual(
                        max_result_download_bytes(), db.setting_default("lalal_max_download_gib") * 1024**3
                    )


if __name__ == "__main__":
    unittest.main()
