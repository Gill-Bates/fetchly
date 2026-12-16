#!/usr/bin/env python3
#
# tests/test_release_tag_order.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""The release tag ordering decides which Docker Hub releases get deleted.

.github/scripts/release_tags.py is exercised directly, against mocked Docker Hub
answers: a wrong selection here is destructive rather than cosmetic.
"""

import contextlib
import http.client
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT_ROOT / ".github" / "scripts" / "release_tags.py"

_spec = importlib.util.spec_from_file_location("release_tags", SCRIPT)
assert _spec is not None and _spec.loader is not None
release_tags = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_tags)

_prune_spec = importlib.util.spec_from_file_location(
    "prune_replaced", PROJECT_ROOT / ".github" / "scripts" / "prune_replaced.py"
)
assert _prune_spec is not None and _prune_spec.loader is not None
prune_replaced = importlib.util.module_from_spec(_prune_spec)
_prune_spec.loader.exec_module(prune_replaced)
VERIFY_SCRIPT = PROJECT_ROOT / ".github" / "scripts" / "verify_manifest.py"
_vspec = importlib.util.spec_from_file_location("verify_manifest", VERIFY_SCRIPT)
assert _vspec is not None and _vspec.loader is not None
verify_manifest = importlib.util.module_from_spec(_vspec)
_vspec.loader.exec_module(verify_manifest)
TRIVY_SCRIPT = PROJECT_ROOT / ".github" / "scripts" / "trivy_summary.py"
_tspec = importlib.util.spec_from_file_location("trivy_summary", TRIVY_SCRIPT)
assert _tspec is not None and _tspec.loader is not None
trivy_summary = importlib.util.module_from_spec(_tspec)
_tspec.loader.exec_module(trivy_summary)

NEW = "sha256:" + "a" * 64
OLD = "sha256:" + "b" * 64


class ReleaseTagOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.key = staticmethod(release_tags.key)

    def test_architecture_fragments_are_not_versions(self) -> None:
        # Build artefacts of the workflow itself; comparing them as prereleases
        # of their own version would make every release look outdated.
        for tag in ("1.6-amd64", "1.6-arm64", "latest", "sha-abc123"):
            with self.subTest(tag=tag):
                self.assertIsNone(self.key(tag))

    def test_prerelease_sorts_below_its_release(self) -> None:
        self.assertLess(self.key("1.6-rc.1"), self.key("1.6"))

    def test_numeric_prerelease_parts_compare_as_numbers(self) -> None:
        # Lexicographic suffix comparison puts rc.10 below rc.2 and would let a
        # re-run of rc.2 prune the newer rc.10.
        self.assertLess(self.key("1.6-rc.2"), self.key("1.6-rc.10"))
        self.assertLess(self.key("1.6-rc.9"), self.key("1.6-rc.11"))

    def test_named_prerelease_parts_stay_comparable(self) -> None:
        self.assertLess(self.key("1.6-alpha.1"), self.key("1.6-beta.1"))
        self.assertLess(self.key("1.6-rc.1"), self.key("1.6-rc.1.1"))

    def test_two_and_three_component_versions_are_one_version(self) -> None:
        # fetchly tags both shapes (v1.4, v1.3.0); treating 1.6 as older than
        # 1.6.0 would let one prune the other.
        self.assertEqual(self.key("1.6"), self.key("1.6.0"))
        self.assertLess(self.key("1.6"), self.key("1.6.1"))

    def test_release_components_compare_numerically(self) -> None:
        self.assertLess(self.key("1.9"), self.key("1.10"))
        self.assertLess(self.key("1.10"), self.key("2.0"))

    def test_longer_versions_are_not_truncated_into_equality(self) -> None:
        self.assertLess(self.key("1.6.0"), self.key("1.6.0.1"))

    def test_dotless_numbers_are_not_releases(self) -> None:
        # A date-like tag would otherwise outrank every release and block 'latest'.
        self.assertIsNone(self.key("20260401"))
        self.assertEqual(release_tags.decide_latest("1.6.0", {"20260401": NEW})[0], True)


class FakeHub:
    """Serves the tag listing in pages of two and records deletions."""

    def __init__(self, tags, overrides=None):
        self.tags = dict(tags)
        self.overrides = overrides or {}
        self.deleted = []

    def __call__(self, method, url, token=None, payload=None):
        if method == "POST":
            return 200, b'{"token": "hub-jwt"}'
        path, _, query = url.partition("?")
        if method == "DELETE":
            tag = path.rsplit("/", 1)[1]
            self.deleted.append(tag)
            del self.tags[tag]
            return 204, b""
        if not query:
            return (200 if path.rsplit("/", 1)[1] in self.tags else 404), b""
        page = int(query.partition("&page=")[2] or 1)
        if page in self.overrides:
            return self.overrides[page]
        names = sorted(self.tags)
        following = f"{path}?page_size=100&page={page + 1}" if page * 2 < len(names) else None
        results = [{"name": n, "digest": self.tags[n]} for n in names[(page - 1) * 2 : page * 2]]
        return 200, json.dumps({"results": results, "next": following}).encode()


class ReleasePruneTests(unittest.TestCase):
    PUBLISHED = {
        "1.2.0": OLD,
        "1.3.3": OLD,
        "1.3.3-arm64": OLD,
        "1.3.4": NEW,
        "1.3.4-amd64": OLD,
        "1.3.4-rc.1": OLD,
        "latest": NEW,
        "sha256-abc.sig": OLD,
        "edge": OLD,
        "buildcache-amd64": OLD,
        "buildcache-arm64": OLD,
    }

    def prune(self, version, tags, overrides=None):
        hub = FakeHub(tags, overrides)
        output = io.StringIO()
        with mock.patch.object(release_tags, "request", hub), contextlib.redirect_stdout(output):
            release_tags.prune(version, "owner", "secret-pat")
        self.assertNotIn("secret-pat", output.getvalue())
        return hub.deleted

    def test_only_older_releases_are_deleted_across_pages(self) -> None:
        self.assertEqual(self.prune("1.3.4", self.PUBLISHED), ["1.2.0", "1.3.3", "1.3.3-arm64", "1.3.4-rc.1"])

    def test_rerun_of_an_older_release_deletes_nothing(self) -> None:
        self.assertEqual(self.prune("1.3.3", self.PUBLISHED), [])

    def test_prerelease_deletes_nothing(self) -> None:
        self.assertEqual(self.prune("1.4.0-rc.1", {**self.PUBLISHED, "1.4.0-rc.1": OLD}), [])

    def test_unexpected_answers_delete_nothing(self) -> None:
        cases = {
            "server error on a later page": {2: (500, b"")},
            "not json": {1: (200, b"<html>")},
            "missing results": {1: (200, b'{"next": null}')},
            "foreign next link": {1: (200, b'{"results": [], "next": "https://example.org/x"}')},
        }
        for name, overrides in cases.items():
            with self.subTest(name), self.assertRaises(release_tags.PruneError):
                self.prune("1.3.4", self.PUBLISHED, overrides)

    def test_unverified_publication_deletes_nothing(self) -> None:
        for latest in (OLD, None):
            with self.subTest(latest=latest), self.assertRaises(release_tags.PruneError):
                self.prune("1.3.4", {**self.PUBLISHED, "latest": latest})


class LatestDecisionTests(unittest.TestCase):
    """`latest` follows the highest published stable release (the review's stated assumption)."""

    def decide(self, version, tags):
        return release_tags.decide_latest(version, tags)[0]

    def test_comparison_matrix(self) -> None:
        cases = [
            ("1.4", ["1.3"], True),
            ("1.4", ["1.4", "1.3"], True),
            ("1.4", ["1.5-rc.1", "1.3"], True),
            ("1.4", ["1.5", "1.3"], False),
            ("1.4", ["1.5", "1.5-rc.1"], False),
            ("1.3", ["1.4", "1.3"], False),
            ("1.4.0", ["1.4"], True),
            ("1.4-rc.1", ["1.3"], False),
            ("1.4-rc.1", [], False),
            ("1.4", ["1.5-amd64", "latest"], True),
        ]
        for version, tags, expected in cases:
            with self.subTest(version=version, tags=tags):
                self.assertEqual(self.decide(version, dict.fromkeys(tags)), expected)

    def test_higher_prerelease_still_blocks_pruning(self) -> None:
        self.assertEqual(release_tags.newer_than("1.4", ["1.5-rc.1", "1.3"]), ["1.5-rc.1"])
        self.assertEqual(release_tags.newer_stable_than("1.4", ["1.5-rc.1", "1.3"]), [])

    def test_unparseable_version_is_an_error(self) -> None:
        with self.assertRaises(release_tags.PruneError):
            release_tags.decide_latest("nightly", {})

    def test_decide_latest_relists_hub_and_ignores_earlier_decisions(self) -> None:
        # Scenario: 1.4 was marked newest, 1.5 was published afterwards, then 1.4 is re-run.
        hub = FakeHub({"1.4": NEW, "1.5": OLD})
        output, errors = io.StringIO(), io.StringIO()
        env = {"VERSION": "1.4", "DOCKERHUB_USERNAME": "owner", "DOCKERHUB_TOKEN": "secret-pat"}
        with (
            mock.patch.object(release_tags, "request", hub),
            mock.patch.dict("os.environ", env),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(errors),
        ):
            status = release_tags.main(["decide-latest"])
        self.assertEqual(status, 0)
        self.assertEqual(output.getvalue(), "publish_latest=false\n")

    def test_decide_latest_fails_on_an_incomplete_listing(self) -> None:
        hub = FakeHub({"1.3": OLD, "1.4": NEW, "1.5": OLD}, {2: (500, b"")})
        env = {"VERSION": "1.4", "DOCKERHUB_USERNAME": "owner", "DOCKERHUB_TOKEN": "secret-pat"}
        output = io.StringIO()
        with (
            mock.patch.object(release_tags, "request", hub),
            mock.patch.dict("os.environ", env),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            status = release_tags.main(["decide-latest"])
        self.assertEqual(status, 1)
        self.assertNotIn("publish_latest", output.getvalue())


AMD = "sha256:" + "1" * 64
ARM = "sha256:" + "2" * 64
EXPECTED = {"linux/amd64": AMD, "linux/arm64": ARM}


def index(*entries):
    manifests = [{"digest": d, "platform": {"os": o, "architecture": a}} for o, a, d in entries]
    return json.dumps({"manifests": manifests}).encode()


class VerifyManifestTests(unittest.TestCase):
    def check(self, raw, expected=None):
        return verify_manifest.verify(raw, EXPECTED if expected is None else expected)

    def test_correct_multi_arch_index_passes_and_ignores_attestations(self) -> None:
        raw = index(("linux", "amd64", AMD), ("linux", "arm64", ARM), ("unknown", "unknown", "sha256:" + "9" * 64))
        self.assertEqual(self.check(raw), ["linux/amd64", "linux/arm64"])

    def test_identical_digest_on_both_platforms_fails(self) -> None:
        fake = "sha256:" + "f" * 64
        with self.assertRaises(verify_manifest.VerifyError):
            self.check(index(("linux", "amd64", fake), ("linux", "arm64", fake)))

    def test_swapped_digests_fail(self) -> None:
        with self.assertRaises(verify_manifest.VerifyError):
            self.check(index(("linux", "amd64", ARM), ("linux", "arm64", AMD)))

    def test_missing_platform_fails(self) -> None:
        with self.assertRaisesRegex(verify_manifest.VerifyError, "missing platform linux/arm64"):
            self.check(index(("linux", "amd64", AMD)))

    def test_duplicate_platform_fails(self) -> None:
        with self.assertRaisesRegex(verify_manifest.VerifyError, "duplicate platform linux/amd64"):
            self.check(index(("linux", "amd64", AMD), ("linux", "amd64", AMD), ("linux", "arm64", ARM)))

    def test_unexpected_platform_fails(self) -> None:
        with self.assertRaisesRegex(verify_manifest.VerifyError, "unexpected platform linux/s390x"):
            self.check(
                index(("linux", "amd64", AMD), ("linux", "arm64", ARM), ("linux", "s390x", "sha256:" + "3" * 64))
            )

    def test_non_index_input_fails(self) -> None:
        for raw in (b"<html>", b"[]", b'{"layers": []}'):
            with self.subTest(raw=raw), self.assertRaises(verify_manifest.VerifyError):
                self.check(raw)

    def test_expected_map_must_be_well_formed_and_distinct(self) -> None:
        for text in (
            "",
            "linux/amd64 nope",
            f"linux/amd64 {AMD}\nlinux/arm64 {AMD}",
            f"linux/amd64 {AMD}\nlinux/amd64 {ARM}",
        ):
            with self.subTest(text=text), self.assertRaises(verify_manifest.VerifyError):
                verify_manifest.read_expected(text)

    def test_cli_prints_the_index_digest_of_the_raw_bytes(self) -> None:
        import hashlib
        import tempfile

        raw = index(("linux", "amd64", AMD), ("linux", "arm64", ARM))
        with tempfile.TemporaryDirectory() as tmp:
            manifest, expected = Path(tmp, "m.json"), Path(tmp, "e.txt")
            manifest.write_bytes(raw)
            expected.write_text(f"linux/amd64 {AMD}\nlinux/arm64 {ARM}\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
                status = verify_manifest.main([str(manifest), str(expected)])
            self.assertEqual(status, 0)
            self.assertEqual(output.getvalue(), f"index_digest=sha256:{hashlib.sha256(raw).hexdigest()}\n")
            expected.write_text(f"linux/amd64 {ARM}\nlinux/arm64 {AMD}\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(verify_manifest.main([str(manifest), str(expected)]), 1)


def trivy_report(**extra):
    return {"SchemaVersion": 2, "ArtifactName": "fetchly:test", **extra}


def vuln(severity, ident="CVE-2026-0001"):
    return {"Severity": severity, "VulnerabilityID": ident, "PkgName": "pkg", "InstalledVersion": "1.0"}


class TrivySummaryTests(unittest.TestCase):
    def write(self, content):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "trivy.json"
        if content is not None:
            path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return str(path)

    def test_missing_file_is_unknown_not_clean(self) -> None:
        path = self.write(None)
        self.assertTrue(trivy_summary.status_line(path).startswith("❓ UNKNOWN"))
        text, code = trivy_summary.summary_markdown(path, "amd64")
        self.assertIn("ERROR", text)
        self.assertEqual(code, 1)

    def test_invalid_or_empty_json_is_unknown(self) -> None:
        for content in ("", "{not json", "[]", "null", '"text"'):
            with self.subTest(content=content):
                path = self.write(content)
                self.assertTrue(trivy_summary.status_line(path).startswith("❓ UNKNOWN"))
                self.assertEqual(trivy_summary.summary_markdown(path, "arm64")[1], 1)

    def test_json_without_trivy_header_is_unknown(self) -> None:
        path = self.write({"Results": []})
        self.assertTrue(trivy_summary.status_line(path).startswith("❓ UNKNOWN"))

    def test_malformed_results_are_unknown(self) -> None:
        for extra in (
            {"Results": {}},
            {"Results": ["x"]},
            {"Results": [{"Vulnerabilities": {}}]},
            {"Results": [{"Vulnerabilities": [{"VulnerabilityID": "CVE-1"}]}]},
        ):
            with self.subTest(extra=extra):
                self.assertTrue(trivy_summary.status_line(self.write(trivy_report(**extra))).startswith("❓"))

    def test_absent_results_and_empty_list_are_clean(self) -> None:
        for extra in ({}, {"Results": []}, {"Results": [{"Target": "t"}]}, {"Results": [{"Vulnerabilities": []}]}):
            with self.subTest(extra=extra):
                path = self.write(trivy_report(**extra))
                self.assertEqual(trivy_summary.status_line(path), "✅ No HIGH/CRITICAL vulnerabilities found")
                self.assertEqual(trivy_summary.summary_markdown(path, "amd64")[1], 0)

    def test_findings_are_counted_and_other_severities_ignored(self) -> None:
        results = [{"Vulnerabilities": [vuln("CRITICAL"), vuln("HIGH"), vuln("HIGH", "CVE-2"), vuln("LOW")]}]
        path = self.write(trivy_report(Results=results))
        self.assertEqual(trivy_summary.status_line(path), "⚠ 1 CRITICAL, 2 HIGH vulnerabilities")
        text, code = trivy_summary.summary_markdown(path, "amd64")
        self.assertEqual(code, 0)
        self.assertIn("CVE-2026-0001", text)
        self.assertNotIn("LOW", text)

    def test_summary_lists_at_most_twenty_rows(self) -> None:
        results = [{"Vulnerabilities": [vuln("HIGH", f"CVE-{n}") for n in range(30)]}]
        text, _ = trivy_summary.summary_markdown(self.write(trivy_report(Results=results)), "amd64")
        self.assertEqual(text.count("\tpkg\t"), trivy_summary.LISTED_ROWS)

    def test_cli_status_exits_zero_and_summary_fails_on_unknown(self) -> None:
        path = self.write("{")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(trivy_summary.main(["x", "status", path]), 0)
            self.assertEqual(trivy_summary.main(["x", "summary", path, "amd64"]), 1)
        self.assertIn("UNKNOWN", out.getvalue())


def _digest(char):
    return "sha256:" + char * 64


class _FakeRegistry:
    def __init__(self, tags, delete_status=202):
        self.tags = tags
        self.delete_status = delete_status
        self.deleted = []

    def list_tags(self):
        return list(self.tags)

    def manifest(self, reference):
        digest, children = self.tags[reference]
        return 200, digest, {"manifests": [{"digest": child} for child in children]}

    def delete(self, digest):
        self.deleted.append(digest)
        return self.delete_status


class PruneReplacedTests(unittest.TestCase):
    """A rebuild must free the replaced objects, and never one a tag still reaches."""

    def test_replaced_index_and_children_are_deleted_current_ones_kept(self):
        old_index, old_child, new_index, new_child, shared = (_digest(c) for c in "abcde")
        registry = _FakeRegistry({"1.0": (new_index, [new_child, shared])})
        with contextlib.redirect_stdout(io.StringIO()):
            deleted, kept = prune_replaced.prune(registry, [old_index, old_child, shared, new_index])
        self.assertEqual(deleted, [old_index, old_child])
        self.assertEqual(kept, [shared, new_index])
        self.assertEqual(registry.deleted, [old_index, old_child])

    def test_already_gone_counts_as_deleted_other_errors_fail(self):
        gone = _digest("a")
        with contextlib.redirect_stdout(io.StringIO()):
            deleted, _ = prune_replaced.prune(_FakeRegistry({}, delete_status=404), [gone])
        self.assertEqual(deleted, [gone])
        with self.assertRaises(RuntimeError):
            prune_replaced.prune(_FakeRegistry({}, delete_status=403), [gone])

    def test_invalid_digest_deletes_nothing(self):
        registry = _FakeRegistry({})
        with self.assertRaises(ValueError):
            prune_replaced.prune(registry, [_digest("a"), "latest"])
        self.assertEqual(registry.deleted, [])

    def test_transport_failures_become_runtime_errors_and_close_the_connection(self):
        broken = mock.Mock()
        broken.request.side_effect = http.client.IncompleteRead(b"")
        with mock.patch.object(prune_replaced.http.client, "HTTPSConnection", return_value=broken):
            with self.assertRaises(RuntimeError):
                prune_replaced.Registry("owner/fetchly", "t").list_tags()
            with (
                mock.patch.dict("os.environ", {"DOCKERHUB_USERNAME": "u", "DOCKERHUB_TOKEN": "p"}),
                self.assertRaises(RuntimeError),
            ):
                prune_replaced.login("owner/fetchly")
        self.assertEqual(broken.close.call_count, 2)

    def test_login_without_a_token_is_an_error(self):
        answer = mock.Mock()
        answer.getresponse.return_value.status = 200
        answer.getresponse.return_value.read.return_value = b"{}"
        with (
            mock.patch.object(prune_replaced.http.client, "HTTPSConnection", return_value=answer),
            mock.patch.dict("os.environ", {"DOCKERHUB_USERNAME": "u", "DOCKERHUB_TOKEN": "p"}),
            self.assertRaises(RuntimeError),
        ):
            prune_replaced.login("owner/fetchly")
        answer.close.assert_called_once()

    def test_missing_environment_is_reported_not_raised(self):
        errors = io.StringIO()
        with (
            mock.patch.dict("os.environ", {}, clear=True),
            contextlib.redirect_stderr(errors),
        ):
            self.assertEqual(prune_replaced.main(["x", "prune", "f.json"]), 1)
        self.assertIn("ERROR", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
