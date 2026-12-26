#!/usr/bin/env python3
#
# tests/test_mobile_settings_layout.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import unittest
from pathlib import Path


class MobileSettingsLayoutTests(unittest.TestCase):
    def test_settings_main_keeps_space_before_the_footer_on_mobile(self) -> None:
        stylesheet = Path(__file__).resolve().parents[1] / "app" / "static" / "style.css"

        self.assertIn(
            "    .app-root--settings .app-main {\n        padding-bottom: var(--space-6);\n    }",
            stylesheet.read_text(),
        )

    def test_platform_rows_stay_compact_with_a_row_sized_touch_target(self) -> None:
        stylesheet = (Path(__file__).resolve().parents[1] / "app" / "static" / "style.css").read_text()

        def rule(selector: str) -> str:
            return stylesheet.split(f"\n{selector} {{\n", 1)[1].split("}", 1)[0]

        row = rule(".platform-list__row")
        self.assertIn("min-height: 3.25rem;", row)
        self.assertIn("position: relative;", row)
        self.assertIn("inset: 0;", rule(".platform-list__toggle .form-check-label::after"))
        self.assertIn("color: var(--text-hint);", rule(".platform-list__meta"))
