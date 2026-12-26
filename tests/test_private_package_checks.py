#!/usr/bin/env python3
#
# tests/test_private_package_checks.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""The registry cache layer scan keeps private sources out of the published build cache.
The wheel and tree allowlist is the shared checker pinned in docker/Dockerfile.wheels.
"""

import hashlib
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
    components = _load("release_components", PROJECT_ROOT / ".github" / "scripts" / "release-components.py")
    native = _load("native_inventory", PROJECT_ROOT / ".github" / "scripts" / "native_inventory.py")
    native_gate = _load("native_evaluator", PROJECT_ROOT / ".github" / "scripts" / "native_evaluator.py")
    native_cli = _load("release_native", PROJECT_ROOT / ".github" / "scripts" / "release-native.py")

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
        self.assertEqual(record["sbom_sha256"], hashlib.sha256(self.document.read_bytes()).hexdigest())
        with mock.patch.object(Path, "stat", return_value=mock.Mock(st_size=16 * 1024 * 1024 + 1)):
            with self.assertRaisesRegex(sbom.ScanError, "16 MiB"):
                sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
        with self.assertRaises(sbom.ScanError):
            sbom.prepare(self.report, self.document, "sha256:" + "b" * 64, "linux/amd64")
        with self.assertRaisesRegex(sbom.ScanError, "scanned image platform"):
            sbom.prepare(self.report, self.document, self.image_id, "linux/arm64")
        self.document.write_text('{"bomFormat":"CycloneDX","components":[{"name":"os-pkgs","version":"1.0"}]}')
        with self.assertRaisesRegex(sbom.ScanError, "omits packages"):
            sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")

    def _set_packages(self, packages, components):
        report = json.loads(self.report.read_text(encoding="utf-8"))
        report["Results"][0]["Packages"] = packages
        self.report.write_text(json.dumps(report), encoding="utf-8")
        self.document.write_text(
            json.dumps(
                {"bomFormat": "CycloneDX", "components": [*components, {"name": "lang-pkgs", "version": "1.0"}]}
            ),
            encoding="utf-8",
        )

    def test_debian_full_versions_without_purls_preserve_release_and_epoch(self):
        for epoch, release, version in ((0, "12", "2.41-12"), (2, "12", "2:2.41-12"), (2, "", "2:2.41")):
            with self.subTest(epoch=epoch, release=release):
                self._set_packages(
                    [{"Name": "util-linux", "Version": "2.41", "Release": release, "Epoch": epoch}],
                    [{"name": "util-linux", "version": version}],
                )
                self.assertEqual(
                    sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")["image_id"], self.image_id
                )
                self._set_packages(
                    [{"Name": "util-linux", "Version": "2.41", "Release": release, "Epoch": epoch}],
                    [{"name": "util-linux", "version": "2.41"}],
                )
                with self.assertRaisesRegex(sbom.ScanError, "omits packages"):
                    sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")

    def test_canonical_purls_preserve_namespaces_and_os_identity(self):
        # Trivy v0.70.0 pkg/sbom/io/encode.go uses PURL names/groups and versions.
        cases = (
            ("@scope/widget", "@scope", "widget", "pkg:npm/%40scope/widget@1.0"),
            ("org.example:widget", "org.example", "widget", "pkg:maven/org.example/widget@1.0"),
            ("util-linux", "", "util-linux", "pkg:deb/debian/util-linux@2.41-12?arch=amd64&distro=debian-13&epoch=2"),
        )
        for raw_name, group, name, purl in cases:
            with self.subTest(purl=purl):
                package = {"Name": raw_name, "Version": "1.0", "Identifier": {"PURL": purl}}
                version = "1.0"
                if raw_name == "util-linux":
                    package.update(Version="2.41", Release="12", Epoch=2)
                    version = "2:2.41-12"
                component = {"group": group, "name": name, "version": version, "purl": purl}
                self._set_packages([package], [component])
                sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
                self._set_packages([package], [{key: value for key, value in component.items() if key != "purl"}])
                sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
                fallback = {key: value for key, value in component.items() if key != "purl"}
                self._set_packages([package], [{**fallback, "group": "other"}])
                with self.assertRaisesRegex(sbom.ScanError, "omits packages"):
                    sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
                other_purl = purl.replace("scope", "other").replace("org.example", "other").replace("amd64", "arm64")
                self._set_packages([package], [{**component, "purl": other_purl}])
                with self.assertRaisesRegex(sbom.ScanError, "omits packages"):
                    sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
                self._set_packages([package], [])
                with self.assertRaisesRegex(sbom.ScanError, "omits packages"):
                    sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")

    def test_malformed_package_identities_cannot_establish_coverage(self):
        for invalid in (
            {"Name": "", "Version": "1"},
            {"Name": "pkg", "Version": None},
            {"Name": "pkg", "Version": "1", "Epoch": True},
        ):
            with self.subTest(package=invalid):
                self._set_packages([invalid], [{"name": "pkg", "version": "1"}])
                with self.assertRaisesRegex(sbom.ScanError, "malformed scan package"):
                    sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
        for purl in ("not-a-purl", "pkg:npm/@1", "pkg:npm/pkg", "pkg:npm/pkg@1%xx", "pkg:npm/pkg@1?arch=x&arch=y", 7):
            for side in ("scan", "sbom"):
                with self.subTest(purl=purl, side=side):
                    package = {"Name": "pkg", "Version": "1"}
                    component = {"name": "pkg", "version": "1"}
                    if side == "scan":
                        package["Identifier"] = {"PURL": purl}
                    else:
                        component["purl"] = purl
                    self._set_packages([package], [component])
                    with self.assertRaisesRegex(sbom.ScanError, "malformed|duplicate"):
                        sbom.prepare(self.report, self.document, self.image_id, "linux/amd64")
        for component in ({"version": "1"}, {"name": "pkg", "version": []}, {"name": "pkg", "group": None}):
            with self.subTest(component=component):
                self._set_packages([{"Name": "pkg", "Version": "1"}], [component])
                with self.assertRaisesRegex(sbom.ScanError, "malformed SBOM component"):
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


class ComponentGateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.image_id = "sha256:" + "a" * 64
        self.ignores = self.root / "ignores"
        self.ignores.write_text("", encoding="utf-8")
        self.record = {
            "name": "wavesurfer.js",
            "version": "7.10.1",
            "source_url": "https://unpkg.com/wavesurfer.js@7.10.1",
            "image_id": self.image_id,
            "files": [],
        }
        for relative in components.FILES:
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"bundle bytes")
            self.record["files"].append({"path": relative, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        self.report = {
            "SchemaVersion": 2,
            "ArtifactName": "sbom.cdx.json",
            "Results": [
                {"Class": "lang-pkgs", "Type": "node-pkg", "Packages": [{"Name": "wavesurfer.js", "Version": "7.10.1"}]}
            ],
        }

    def evaluate(self):
        return components.evaluate(self.record, self.report, self.image_id, "sbom.cdx.json", self.ignores)

    def test_supported_identity_and_exact_bytes_pass(self):
        components.verify_bytes(self.record, self.root)
        self.assertEqual(components.sbom(self.record)["components"][0]["purl"], "pkg:npm/wavesurfer.js@7.10.1")
        self.assertEqual(self.evaluate(), 0)
        (self.root / components.FILES[1]).write_bytes(b"changed")
        with self.assertRaisesRegex(components.ScanError, "bytes differ"):
            components.verify_bytes(self.record, self.root)

    def test_unsupported_malformed_and_missing_inventory_fail_closed(self):
        for key, value in (
            ("name", "ffmpeg"),
            ("version", "latest"),
            ("source_url", "http://example.com"),
            ("files", []),
            ("files", [{"path": "../escape", "sha256": "a" * 64}]),
        ):
            with self.subTest(key=key, value=value):
                with self.assertRaises(components.ScanError):
                    components.validate({**self.record, key: value})
        (self.root / components.FILES[0]).unlink()
        with self.assertRaisesRegex(components.ScanError, "missing"):
            components.verify_bytes(self.record, self.root)

    def test_missing_scanner_identity_or_wrong_image_fails_closed(self):
        self.record["image_id"] = "sha256:" + "b" * 64
        with self.assertRaisesRegex(components.ScanError, "another image"):
            self.evaluate()
        self.record["image_id"] = self.image_id
        wrong_package = {"Name": "wavesurfer.js", "Version": "1"}
        for result in (
            [],
            [{"Class": "lang-pkgs", "Type": "generic", "Packages": []}],
            [{"Class": "lang-pkgs", "Type": "node-pkg", "Packages": [wrong_package]}],
        ):
            with self.subTest(result=result):
                self.report["Results"] = result
                with self.assertRaises(components.ScanError):
                    self.evaluate()

    def test_fixable_security_findings_block_and_expired_ignores_do_not_hide_them(self):
        finding = {
            "PkgName": "wavesurfer.js",
            "InstalledVersion": "7.10.1",
            "VulnerabilityID": "CVE-2026-1",
            "Severity": "HIGH",
            "FixedVersion": "7.10.2",
        }
        self.report["Results"][0]["Vulnerabilities"] = [finding]
        self.assertEqual(self.evaluate(), 1)
        self.ignores.write_text("CVE-2026-1 exp:2000-01-01\n", encoding="utf-8")
        self.assertEqual(self.evaluate(), 1)
        finding["FixedVersion"] = ""
        self.assertEqual(self.evaluate(), 0)
        finding["InstalledVersion"] = None
        with self.assertRaisesRegex(components.ScanError, "malformed"):
            self.evaluate()

    def test_malformed_report_and_finding_lists_fail_closed(self):
        for raw in ("{}", "[]", '{"SchemaVersion":2,"Results":[null]}'):
            path = self.root / "bad.json"
            path.write_text(raw, encoding="utf-8")
            with self.assertRaises(components.ScanError):
                components.load_report(path)
        for findings in ({}, "", [None]):
            self.report["Results"][0]["Vulnerabilities"] = findings
            with self.assertRaisesRegex(components.ScanError, "malformed"):
                self.evaluate()

    def test_workflow_blocks_checked_image_until_complete_component_evidence(self):
        workflow = (PROJECT_ROOT / ".github/workflows/docker-build.yml").read_text(encoding="utf-8")
        self.assertLess(workflow.index("release-components.py evaluate"), workflow.index("name: Save checked image"))
        component_scan = workflow.split("name: Scan the WaveSurfer component SBOM", 1)[1].split(
            "name: Generate platform SBOM", 1
        )[0]
        for token in (
            "scan-type: sbom",
            "list-all-pkgs: true",
            "scanners: vuln",
            "TRIVY_IGNOREFILE: /dev/null",
            "if: always()",
            "component-findings-",
        ):
            self.assertIn(token, component_scan)
        self.assertNotIn("ignore-unfixed: true", component_scan)
        dockerfile = (PROJECT_ROOT / "docker/Dockerfile").read_text(encoding="utf-8")
        self.assertIn("/usr/share/fetchly/components/wavesurfer.json", dockerfile)
        self.assertIn("hashlib.sha256", dockerfile)


class NativeGoGateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.binary = self.root / "binary"
        self.binary.write_bytes(b"compressed bytes")
        self.image_id = "sha256:" + "a" * 64
        self.ignores = self.root / "ignores"
        self.ignores.write_text("", encoding="utf-8")
        self.record = {
            "name": "librespeed-cli",
            "version": "1.0.15",
            "architecture": "amd64",
            "source_url": "https://github.com/librespeed/speedtest-cli/releases/download/v1.0.15/"
            "librespeed-cli_1.0.15_linux_amd64.tar.gz",
            "archive_sha256": "b" * 64,
            "path": native.BINARY,
            "sha256": hashlib.sha256(self.binary.read_bytes()).hexdigest(),
            "scan_sha256": "c" * 64,
            "image_id": self.image_id,
            "go_buildinfo": "binary: go1.27.2\n\tpath\tcommand-line-arguments\n"
            "\tdep\tgithub.com/librespeed/speedtest-cli\t(devel)\n"
            "\tdep\tgolang.org/x/net\tv0.57.0\th1:" + "a" * 43 + "=\n"
            "\tbuild\tGOOS=linux\n\tbuild\tGOARCH=amd64\n\tbuild\tCGO_ENABLED=0\n",
        }
        self.record["packages"] = native.go_packages(self.record["go_buildinfo"], self.record)
        self.report = {
            "SchemaVersion": 2,
            "ArtifactType": "cyclonedx",
            "ArtifactName": "sbom.cdx.json",
            "Results": [
                {
                    "Class": "lang-pkgs",
                    "Type": "gobinary",
                    "Packages": [
                        {"Name": item["name"], "Version": item["version"]} for item in self.record["packages"]
                    ],
                }
            ],
        }

    def evaluate(self):
        return native_gate.evaluate(self.record, self.report, self.image_id, "sbom.cdx.json", self.ignores)

    def test_exact_bytes_and_all_embedded_identities_are_required(self):
        native.verify_bytes(self.record, self.binary)
        self.assertEqual(self.evaluate(), 0)
        self.assertIn("pkg:golang/stdlib@v1.27.2", json.dumps(native.sbom(self.record)))
        self.binary.write_bytes(b"swapped")
        with self.assertRaisesRegex(native.ScanError, "bytes differ"):
            native.verify_bytes(self.record, self.binary)
        self.binary.unlink()
        with self.assertRaisesRegex(native.ScanError, "missing"):
            native.verify_bytes(self.record, self.binary)
        self.report["Results"][0]["Packages"].pop()
        with self.assertRaisesRegex(native.ScanError, "omits"):
            self.evaluate()

    def test_malformed_or_foreign_provenance_cannot_pass(self):
        for key, value in (
            ("version", "latest"),
            ("path", "../escape"),
            ("sha256", "x"),
            ("architecture", "riscv64"),
            ("source_url", "http://example.com"),
        ):
            with self.subTest(key=key), self.assertRaises(native.ScanError):
                native.validate({**self.record, key: value})
        self.record["image_id"] = "sha256:" + "d" * 64
        with self.assertRaisesRegex(native.ScanError, "another image"):
            self.evaluate()

    def test_replacements_wrong_platform_and_unversioned_dependencies_fail_closed(self):
        for suffix in ("\t=>\tother\tv1.0.0\n", "\tdep\tunknown\t(devel)\n"):
            with self.assertRaises(native.ScanError):
                native.go_packages(self.record["go_buildinfo"] + suffix, self.record)
        with self.assertRaisesRegex(native.ScanError, "platform"):
            native.go_packages(self.record["go_buildinfo"].replace("GOARCH=amd64", "GOARCH=arm64"), self.record)
        self.record["packages"].pop()
        with self.assertRaisesRegex(native.ScanError, "differs"):
            native.sbom(self.record)

    def test_wrong_artifact_class_and_malformed_findings_fail_closed(self):
        for key, value in (("ArtifactType", "filesystem"), ("ArtifactName", "foreign"), ("Results", [])):
            with mock.patch.dict(self.report, {key: value}), self.assertRaises(native.ScanError):
                self.evaluate()
        result = self.report["Results"][0]
        for value in ("gomod", "generic", "node-pkg"):
            with mock.patch.dict(result, {"Type": value}), self.assertRaises(native.ScanError):
                self.evaluate()
        for value in ({}, [None], [{"PkgName": "stdlib", "InstalledVersion": None}]):
            with mock.patch.dict(result, {"Vulnerabilities": value}), self.assertRaises(native.ScanError):
                self.evaluate()

    def test_fixable_and_unfixed_counts_keep_expiring_ignore_policy(self):
        finding = {
            "PkgName": "stdlib",
            "InstalledVersion": "v1.27.2",
            "VulnerabilityID": "CVE-2026-1",
            "Severity": "HIGH",
            "FixedVersion": "1.27.3",
        }
        self.report["Results"][0]["Vulnerabilities"] = [finding]
        self.assertEqual(self.evaluate(), 1)
        self.ignores.write_text("CVE-2026-1 exp:2999-01-01\n", encoding="utf-8")
        self.assertEqual(self.evaluate(), 0)
        self.ignores.write_text("CVE-2026-1 exp:2000-01-01\n", encoding="utf-8")
        self.assertEqual(self.evaluate(), 1)
        finding["FixedVersion"] = ""
        self.assertEqual(self.evaluate(), 0)

    def test_scanner_failure_and_missing_enabled_log_cannot_be_clean(self):
        (self.root / "inventory.json").write_text(json.dumps(self.record), encoding="utf-8")
        (self.root / "sbom.cdx.json").write_text(json.dumps(native.sbom(self.record)), encoding="utf-8")
        with mock.patch.object(native_cli.subprocess, "run", return_value=mock.Mock(returncode=1)) as run:
            with mock.patch.dict(native_cli.os.environ, {"TRIVY_IGNORE_UNFIXED": "true"}):
                with self.assertRaisesRegex(native.ScanError, "scanner failed"):
                    native_cli.scan(self.root, "trivy", self.root / "cache")
        self.assertNotIn("TRIVY_IGNORE_UNFIXED", run.call_args.kwargs["env"])
        command = run.call_args.args[0]
        self.assertNotIn("--ignore-unfixed", command)
        self.assertEqual(command[command.index("--config") + 1], "")
        self.assertEqual(command[command.index("--ignorefile") + 1], "")
        with self.assertRaisesRegex(native.ScanError, "completion"):
            native_cli.judge(self.image_id, self.root, self.ignores)
        (self.root / "scanner-exit.txt").write_text("0\n", encoding="utf-8")
        with self.assertRaisesRegex(native.ScanError, "lacks"):
            native_cli.judge(self.image_id, self.root, self.ignores)


if __name__ == "__main__":
    unittest.main()
