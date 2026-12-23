#!/usr/bin/env python3
#
# tests/test_private_package_checks.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""The registry cache layer scan keeps private sources out of the published build cache.
The wheel and tree allowlist is the shared checker pinned in docker/Dockerfile.wheels.
"""

import importlib.util
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cache_scan = _load("scan_cache_layers", PROJECT_ROOT / ".github" / "scripts" / "scan_cache_layers.py")

SO = "gillbates_geoip/_core.cpython-314-x86_64-linux-gnu.so"


class CacheLayerScanTests(unittest.TestCase):
    def test_private_sources_are_flagged(self):
        for path in (
            "venv/lib/python3.14/site-packages/gillbates_geoip/core.py",
            "build/gillbates_geoip/core.c",
            "x/gillbates_geoip/__pycache__/a.pyc",
            "tmp/python-libraries/packages/geoip/pyproject.toml",
            "tmp/pip-wheel-abc123/src/x",
            "a/.git/config",
        ):
            self.assertIsNotNone(cache_scan.forbidden(path), path)

    def test_compiled_modules_and_public_files_pass(self):
        for path in (
            "venv/lib/python3.14/site-packages/gillbates_geoip/__init__.py",
            f"venv/lib/python3.14/site-packages/{SO}",
            "tmp/libs-wheels/gillbates_geoip-0.12.0-cp314-cp314-linux_x86_64.whl",
            "usr/include/python3.14/Python.h",
            "usr/share/git-core/templates/description",
            "app/.gitattributes",
        ):
            self.assertIsNone(cache_scan.forbidden(path), path)

    def test_redirect_without_query_keeps_the_path_clean(self):
        redirect = mock.Mock(status=302)
        redirect.getheader.return_value = "https://cdn.example:8443/blob/abc"
        final = mock.Mock(status=200)
        connections = [mock.Mock(), mock.Mock()]
        connections[0].getresponse.return_value = redirect
        connections[1].getresponse.return_value = final
        with mock.patch.object(cache_scan.http.client, "HTTPSConnection", side_effect=connections) as factory:
            self.assertIs(cache_scan.get("registry.example", "/v2/x", {"Authorization": "Bearer t"}), final)
        factory.assert_called_with("cdn.example:8443", timeout=120)
        connections[1].request.assert_called_once_with("GET", "/blob/abc", headers={})


if __name__ == "__main__":
    unittest.main()
