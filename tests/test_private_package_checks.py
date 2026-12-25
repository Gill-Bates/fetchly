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
import json
import sys
import tempfile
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
with mock.patch.object(sys, "path", [str(PROJECT_ROOT / ".github" / "scripts"), *sys.path]):
    sbom = _load("release_sbom", PROJECT_ROOT / ".github" / "scripts" / "release_sbom.py")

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


class ImageSbomBindingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.image_id = "sha256:" + "a" * 64
        self.report = self.root / "report.json"
        self.document = self.root / "sbom.json"
        self.binding = self.root / "binding.json"
        self.report.write_text(
            json.dumps(
                {
                    "SchemaVersion": 2,
                    "ArtifactName": self.image_id,
                    "Metadata": {"ImageConfig": {"os": "linux", "architecture": "amd64"}},
                    "Results": [
                        {"Class": cls, "Target": cls, "Packages": [{"Name": cls, "Version": "1.0"}]}
                        for cls in ("os-pkgs", "lang-pkgs")
                    ],
                }
            ),
            encoding="utf-8",
        )
        self.document.write_text(
            json.dumps(
                {
                    "bomFormat": "CycloneDX",
                    "components": [{"name": cls, "version": "1.0"} for cls in ("os-pkgs", "lang-pkgs")],
                }
            ),
            encoding="utf-8",
        )

    def test_binding_requires_the_scanned_image_and_every_package(self):
        record = sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
        self.assertEqual(record["image_id"], self.image_id)
        self.assertEqual(record["platform"], "linux/amd64")
        with self.assertRaises(sbom.ScanError):
            sbom.prepare(self.report, self.document, "sha256:" + "b" * 64, "linux/amd64")
        with self.assertRaisesRegex(sbom.ScanError, "scanned image platform"):
            sbom.prepare(self.report, self.document, self.image_id, "linux/arm64")
        self.document.write_text('{"bomFormat":"CycloneDX","components":[{"name":"os-pkgs","version":"1.0"}]}')
        with self.assertRaisesRegex(sbom.ScanError, "omits packages"):
            sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")

    def test_changed_sbom_or_swapped_platform_cannot_be_attested(self):
        record = sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
        self.binding.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(sbom.verify(self.binding, self.document, "linux/amd64"), record)
        with self.assertRaisesRegex(sbom.ScanError, "platform differs"):
            sbom.verify(self.binding, self.document, "linux/arm64")
        self.document.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(sbom.ScanError, "bytes differ"):
            sbom.verify(self.binding, self.document, "linux/amd64")

    def test_attestation_refuses_a_digest_other_than_the_push_output(self):
        record = sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
        record["registry_digest"] = "sha256:" + "b" * 64
        self.binding.write_text(json.dumps(record), encoding="utf-8")
        digest_file = self.root / "digest"
        digest_file.write_text("sha256:" + "c" * 64, encoding="utf-8")
        argv = [
            "release_sbom.py",
            "verify",
            "--platform",
            "linux/amd64",
            "--sbom",
            str(self.document),
            "--binding",
            str(self.binding),
            "--digest-file",
            str(digest_file),
        ]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(sbom, "write_outputs") as output:
            self.assertEqual(sbom.main(), 2)
            output.assert_not_called()
        digest_file.write_text(record["registry_digest"], encoding="utf-8")
        with mock.patch.object(sys, "argv", argv), mock.patch.object(sbom, "write_outputs") as output:
            self.assertEqual(sbom.main(), 0)
            output.assert_called_once_with({"platform_digest": record["registry_digest"]})


if __name__ == "__main__":
    unittest.main()
