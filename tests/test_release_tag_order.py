#!/usr/bin/env python3
#
# tests/test_release_tag_order.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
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
        "sha256-" + "d" * 64: NEW,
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

    def test_all_release_history_and_fragments_are_retained(self) -> None:
        self.assertEqual(self.prune("1.3.4", self.PUBLISHED), [])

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
                self.read_tags(overrides)

    def read_tags(self, overrides):
        with mock.patch.object(release_tags, "request", FakeHub(self.PUBLISHED, overrides)):
            return release_tags.list_tags("https://hub.docker.com/v2/tags", "t")

    def test_unverified_publication_deletes_nothing(self) -> None:
        for latest in (OLD, None):
            with self.subTest(latest=latest):
                self.assertEqual(self.prune("1.3.4", {**self.PUBLISHED, "latest": latest}), [])


class LatestDecisionTests(unittest.TestCase):
    """`latest` follows the highest published stable release (the review's stated assumption)."""

    def decide(self, version, tags):
        return release_tags.decide_latest(version, tags)[0]

    def test_comparison_matrix(self) -> None:
        cases = [
            ("1.4.0", ["1.3"], True),
            ("1.4.0", ["1.4", "1.3"], True),
            ("1.4.0", ["1.5-rc.1", "1.3"], True),
            ("1.4.0", ["1.5", "1.3"], False),
            ("1.4.0", ["1.5", "1.5-rc.1"], False),
            ("1.3.0", ["1.4", "1.3"], False),
            ("1.4.0", ["1.4"], True),
            ("1.4.0-rc.1", ["1.3"], False),
            ("1.4.0-rc.1", [], False),
            ("1.4.0", ["1.5-amd64", "latest"], True),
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
        env = {"VERSION": "1.4.0", "DOCKERHUB_USERNAME": "owner", "DOCKERHUB_TOKEN": "secret-pat"}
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
        env = {"VERSION": "1.4.0", "DOCKERHUB_USERNAME": "owner", "DOCKERHUB_TOKEN": "secret-pat"}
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


def _digest(char):
    return "sha256:" + char * 64


def _descriptor(digest, media=None):
    return {
        "digest": digest,
        "size": 100,
        "mediaType": media or "application/vnd.oci.image.manifest.v1+json",
    }


def _manifest(children=(), *, subject=None, annotations=None):
    body = {"schemaVersion": 2}
    if children:
        body.update(mediaType="application/vnd.oci.image.index.v1+json", manifests=[_descriptor(d) for d in children])
    else:
        body.update(
            mediaType="application/vnd.oci.image.manifest.v1+json",
            config=_descriptor(_digest("0"), "application/vnd.oci.image.config.v1+json"),
            layers=[],
        )
    if subject:
        body["subject"] = _descriptor(subject)
    if annotations is not None:
        body["annotations"] = annotations
    return body


class _FakeRegistry:
    image = "owner/fetchly"

    def __init__(self):
        self.intent = {
            "image": self.image,
            "version": "2.0.0",
            "candidate": "candidate-2.0.0-20",
            "index_digest": _digest("a"),
            "replaced_digests": [_digest("b"), _digest("c")],
            "rollback_digest": _digest("d"),
        }
        self.tags = {"2.0.0": _digest("a"), "latest": _digest("a"), "candidate-2.0.0-20": _digest("a")}
        self.objects = {
            _digest("a"): _manifest(
                [_digest("e")],
                annotations={
                    "io.fetchly.release.version": "2.0.0",
                    "io.fetchly.release.previous-digest": _digest("d"),
                    "io.fetchly.release.replaced-digests": ",".join(self.intent["replaced_digests"]),
                },
            ),
            _digest("b"): _manifest([_digest("c")]),
            _digest("c"): _manifest(),
            _digest("d"): _manifest(),
            _digest("e"): _manifest(),
        }
        self.refs = {}
        self.deleted = []
        self.deleted_tags = []
        self.delete_status = 202
        self.on_list = None
        self.list_count = 0
        self.hub_logins = 0

    def list_tags(self):
        self.list_count += 1
        if self.on_list:
            self.on_list(self)
        return list(self.tags)

    def manifest(self, reference):
        digest = self.tags.get(reference, reference)
        body = self.objects.get(digest)
        return (200, digest, body) if body is not None else (404, "", None)

    def referrers(self, digest):
        return [_descriptor(d) for d in self.refs.get(digest, []) if d in self.objects]

    def login_hub(self):
        self.hub_logins += 1

    def delete_tag(self, tag):
        self.deleted_tags.append(tag)
        self.tags.pop(tag, None)
        return 204

    def delete(self, digest):
        if self.delete_status not in (202, 404):
            return self.delete_status
        self.deleted.append(digest)
        self.objects.pop(digest, None)
        return self.delete_status


class PruneReplacedTests(unittest.TestCase):
    """A rebuild must free the replaced objects, and never one a tag still reaches."""

    def test_replaced_index_and_children_are_deleted_current_ones_kept(self):
        registry = _FakeRegistry()
        registry.objects[_digest("a")]["manifests"].append(_descriptor(_digest("c")))
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIsNone(result["error"])
        self.assertEqual(registry.deleted, [_digest("b")])
        self.assertEqual(result["plan"]["kept_digests"], [_digest("c")])
        self.assertIn(_digest("a"), registry.objects)
        self.assertIn(_digest("d"), registry.objects)

    def test_already_gone_counts_as_deleted_other_errors_fail(self):
        registry = _FakeRegistry()
        registry.delete_status = 404
        self.assertIsNone(prune_replaced.prune(registry, registry.intent)["error"])
        self.assertIsNone(prune_replaced.prune(registry, registry.intent)["error"])
        registry = _FakeRegistry()
        registry.delete_status = 403
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIn("403", result["error"])
        self.assertEqual(result["deleted_digests"], [])

    def test_invalid_digest_deletes_nothing(self):
        registry = _FakeRegistry()
        for intent in (["latest"], {**registry.intent, "replaced_digests": ["latest"]}):
            with self.subTest(intent=intent), self.assertRaises(ValueError):
                prune_replaced.prune(registry, intent)
        self.assertEqual(registry.deleted, [])

    def test_preview_is_accountable_read_only_and_prune_does_not_trust_it(self):
        registry = _FakeRegistry()
        first = prune_replaced.preview(registry, registry.intent)
        self.assertEqual(first, prune_replaced.preview(registry, registry.intent))
        self.assertEqual(first["delete_digests"], [_digest("b"), _digest("c")])
        self.assertEqual(registry.deleted, [])
        self.assertEqual(registry.hub_logins, 0)
        registry.tags["edge"] = _digest("b")
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIsNone(result["error"])
        self.assertEqual(registry.deleted, [])

    def test_only_older_same_version_candidate_tags_are_deleted_shared_digest_is_kept(self):
        registry = _FakeRegistry()
        registry.tags.update(
            {
                "candidate-2.0.0-19": _digest("b"),
                "candidate-2.0.0-18": _digest("a"),
                "candidate-2.0.0-21": _digest("d"),
                "candidate-1.0.0-1": _digest("d"),
                "1.0.0": _digest("d"),
                "buildcache-amd64": _digest("c"),
                "unknown": _digest("d"),
            }
        )
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIsNone(result["error"])
        self.assertEqual(registry.deleted_tags, ["candidate-2.0.0-18", "candidate-2.0.0-19"])
        self.assertEqual(registry.deleted, [_digest("b")])
        self.assertIn("candidate-2.0.0-20", registry.tags)
        self.assertIn("candidate-2.0.0-21", registry.tags)
        self.assertIn("candidate-1.0.0-1", registry.tags)

    def test_nested_platform_artifacts_and_candidate_rollback_are_protected(self):
        registry = _FakeRegistry()
        registry.objects[_digest("e")] = _manifest([_digest("c")])
        registry.objects[_digest("f")] = _manifest(subject=_digest("c"))
        registry.refs[_digest("c")] = [_digest("f")]
        registry.tags["candidate-3.0.0-1"] = _digest("1")
        registry.objects[_digest("1")] = _manifest(annotations={"io.fetchly.release.previous-digest": _digest("b")})
        self.assertEqual(prune_replaced.preview(registry, registry.intent)["delete_digests"], [])

    def test_oci_referrers_and_confident_fallback_objects_of_disposable_subject_are_deleted(self):
        registry = _FakeRegistry()
        registry.objects[_digest("f")] = _manifest(subject=_digest("b"))
        registry.refs[_digest("b")] = [_digest("f")]
        registry.objects[_digest("1")] = _manifest([_digest("f")])
        fallback = "sha256-" + "b" * 64
        registry.tags[fallback] = _digest("1")
        registry.tags["sha256-" + "e" * 64 + ".sig"] = _digest("d")
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIsNone(result["error"])
        self.assertEqual(registry.deleted_tags, [fallback])
        self.assertEqual(set(registry.deleted), {_digest(c) for c in "bcf1"})
        self.assertIn("sha256-" + "e" * 64 + ".sig", registry.tags)

    def test_mixed_subject_fallback_is_retained_not_guessed(self):
        registry = _FakeRegistry()
        registry.objects[_digest("f")] = _manifest(subject=_digest("b"))
        registry.objects[_digest("1")] = _manifest(subject=_digest("a"))
        registry.objects[_digest("2")] = _manifest([_digest("f"), _digest("1")])
        fallback = "sha256-" + "b" * 64 + ".att"
        registry.tags[fallback] = _digest("2")
        self.assertEqual(prune_replaced.preview(registry, registry.intent)["delete_tags"], {})
        self.assertEqual(prune_replaced.preview(registry, registry.intent)["delete_digests"], [])

    def test_unproven_signature_association_keeps_named_disposal_subject(self):
        registry = _FakeRegistry()
        registry.tags["sha256-" + "b" * 64 + ".sig"] = _digest("d")
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIsNone(result["error"])
        self.assertEqual(registry.deleted, [])

    def test_parent_before_child_disposal_does_not_depend_on_digest_sort_order(self):
        registry = _FakeRegistry()
        registry.objects[_digest("c")] = _manifest([_digest("b")])
        registry.objects[_digest("b")] = _manifest()
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIsNone(result["error"])
        self.assertEqual(registry.deleted, [_digest("c"), _digest("b")])

    def test_new_obsolete_candidate_after_tag_phase_protects_shared_manifest(self):
        registry = _FakeRegistry()
        registry.tags["candidate-2.0.0-19"] = _digest("b")
        registry.on_list = lambda r: r.tags.update({"candidate-2.0.0-18": _digest("b")}) if r.list_count == 3 else None
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIsNone(result["error"])
        self.assertEqual(registry.deleted_tags, ["candidate-2.0.0-19"])
        self.assertEqual(registry.deleted, [])
        self.assertIn("candidate-2.0.0-18", registry.tags)

    def test_docker_attestation_index_descriptor_protects_associated_object(self):
        registry = _FakeRegistry()
        registry.objects[_digest("f")] = _manifest()
        registry.objects[_digest("1")] = _manifest([_digest("f")])
        registry.objects[_digest("1")]["manifests"][0]["annotations"] = {
            "vnd.docker.reference.digest": _digest("b"),
            "vnd.docker.reference.type": "attestation-manifest",
        }
        registry.tags["attestation"] = _digest("1")
        self.assertEqual(prune_replaced.preview(registry, registry.intent)["delete_digests"], [])

    def test_current_missing_malformed_graph_and_referrer_fail_before_any_mutation(self):
        for corrupt in ("current", "rollback", "nested", "schema", "descriptor", "media", "referrer", "state"):
            with self.subTest(corrupt=corrupt):
                registry = _FakeRegistry()
                if corrupt == "current":
                    registry.tags["2.0.0"] = _digest("d")
                elif corrupt in {"rollback", "nested"}:
                    registry.objects.pop(_digest("d" if corrupt == "rollback" else "c"))
                elif corrupt == "schema":
                    registry.objects[_digest("b")]["schemaVersion"] = 1
                elif corrupt == "descriptor":
                    registry.objects[_digest("b")]["manifests"][0]["size"] = "100"
                elif corrupt == "media":
                    registry.objects[_digest("b")]["mediaType"] = []
                elif corrupt == "referrer":
                    registry.refs[_digest("b")] = [_digest("e")]
                else:
                    registry.intent["rollback_digest"] = ""
                with self.assertRaises((RuntimeError, ValueError)):
                    prune_replaced.prune(registry, registry.intent)
                self.assertEqual(registry.deleted + registry.deleted_tags, [])

    def test_fresh_protection_and_tag_drift_before_delete(self):
        registry = _FakeRegistry()
        registry.on_list = lambda r: r.tags.update({"edge": _digest("b")}) if r.list_count == 2 else None
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIsNone(result["error"])
        self.assertEqual(registry.deleted, [])
        registry = _FakeRegistry()
        registry.tags["candidate-2.0.0-19"] = _digest("b")
        registry.on_list = lambda r: r.tags.update({"candidate-2.0.0-19": _digest("d")}) if r.list_count == 2 else None
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIn("changed", result["error"])
        self.assertEqual(registry.deleted + registry.deleted_tags, [])

    def test_missing_protected_plain_manifest_subject_fails_closed(self):
        registry = _FakeRegistry()
        registry.objects[_digest("e")] = _manifest(subject=_digest("c"))
        registry.objects.pop(_digest("c"))
        with self.assertRaises(RuntimeError):
            prune_replaced.prune(registry, registry.intent)
        self.assertEqual(registry.deleted, [])

    def test_partial_failure_reports_effect_and_rerun_converges(self):
        registry = _FakeRegistry()
        checkpoint = prune_replaced.preview(registry, registry.intent)
        original = registry.delete
        registry.delete = lambda d: 500 if d == _digest("c") else original(d)
        result = prune_replaced.prune(registry, registry.intent)
        self.assertIn("500", result["error"])
        self.assertEqual(result["deleted_digests"], [_digest("b")])
        self.assertEqual(prune_replaced.preview(registry, registry.intent)["already_gone_digests"], [_digest("b")])
        registry.delete = original
        result = prune_replaced.prune(registry, registry.intent, checkpoint)
        self.assertIsNone(result["error"])
        self.assertEqual(result["deleted_digests"], [_digest("c")])

    def test_checkpoint_preserves_dynamic_candidate_children_after_restart(self):
        registry = _FakeRegistry()
        registry.intent["replaced_digests"] = []
        registry.objects[_digest("a")]["annotations"]["io.fetchly.release.replaced-digests"] = ""
        registry.tags["candidate-2.0.0-19"] = _digest("b")
        checkpoint = prune_replaced.preview(registry, registry.intent)
        original = registry.delete
        registry.delete = lambda digest: 500 if digest == _digest("c") else original(digest)
        result = prune_replaced.prune(registry, registry.intent, checkpoint)
        self.assertIn("500", result["error"])
        self.assertNotIn("candidate-2.0.0-19", registry.tags)
        restarted = _FakeRegistry()
        restarted.intent, restarted.tags, restarted.objects = registry.intent, registry.tags, registry.objects
        plan = prune_replaced.preview(restarted, restarted.intent, checkpoint)
        self.assertEqual(plan["delete_digests"], [_digest("c")])
        result = prune_replaced.prune(restarted, restarted.intent, checkpoint)
        self.assertIsNone(result["error"])
        self.assertEqual(result["deleted_digests"], [_digest("c")])
        self.assertIn(_digest("d"), restarted.objects)

    def test_recovery_checkpoint_rejects_foreign_identity_and_missing_retained_graph(self):
        registry = _FakeRegistry()
        checkpoint = prune_replaced.preview(registry, registry.intent)
        with self.assertRaises(ValueError):
            prune_replaced.preview(registry, registry.intent, {**checkpoint, "candidate": "candidate-2.0.0-19"})
        registry.objects.pop(_digest("d"))
        with self.assertRaises(RuntimeError):
            prune_replaced.preview(registry, registry.intent, checkpoint)
        self.assertEqual(registry.deleted, [])

    def test_checkpoint_never_retires_new_unrecorded_candidate_roots(self):
        registry = _FakeRegistry()
        checkpoint = prune_replaced.preview(registry, registry.intent)
        registry.tags["candidate-2.0.0-19"] = _digest("f")
        registry.objects[_digest("f")] = _manifest([_digest("1")])
        registry.objects[_digest("1")] = _manifest()
        result = prune_replaced.prune(registry, registry.intent, checkpoint)
        self.assertIsNone(result["error"])
        self.assertIn("candidate-2.0.0-19", registry.tags)
        self.assertIn(_digest("1"), registry.objects)

    def test_checkpoint_lookup_distinguishes_absence_from_unavailable_or_ambiguous_evidence(self):
        artifact = {"id": 7, "name": "registry-cleanup-checkpoint", "expired": False}
        for artifacts, expected in (([], ""), ([artifact], "7")):
            with (
                mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": "owner/fetchly", "GITHUB_RUN_ID": "20"}),
                mock.patch.object(
                    prune_replaced.subprocess,
                    "run",
                    return_value=mock.Mock(stdout=json.dumps([{"artifacts": artifacts}])),
                ) as request,
                mock.patch.object(prune_replaced, "write_outputs") as output,
            ):
                prune_replaced.checkpoint_id()
                output.assert_called_once_with({"checkpoint_id": expected})
                self.assertIn("repos/owner/fetchly/actions/runs/20/artifacts", request.call_args.args[0])
        for pages in ([{}], [{"artifacts": [artifact, artifact]}], [{"artifacts": [{**artifact, "expired": True}]}]):
            with (
                mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": "owner/fetchly", "GITHUB_RUN_ID": "20"}),
                mock.patch.object(prune_replaced.subprocess, "run", return_value=mock.Mock(stdout=json.dumps(pages))),
                mock.patch.object(prune_replaced, "write_outputs") as output,
                self.assertRaises(ValueError),
            ):
                prune_replaced.checkpoint_id()
            output.assert_not_called()
        with (
            mock.patch.dict("os.environ", {"GITHUB_REPOSITORY": "owner/fetchly", "GITHUB_RUN_ID": "20"}),
            mock.patch.object(prune_replaced.subprocess, "run", side_effect=RuntimeError("artifact API unavailable")),
            mock.patch.object(prune_replaced, "write_outputs") as output,
            self.assertRaises(RuntimeError),
        ):
            prune_replaced.checkpoint_id()
        output.assert_not_called()

    def test_typed_intent_rejects_foreign_image_version_and_candidate_and_bounds(self):
        registry = _FakeRegistry()
        for changed in (
            {"image": "foreign/fetchly"},
            {"version": "2.0"},
            {"candidate": "candidate-1.0.0-20"},
            {"replaced_digests": [_digest("b")] * 513},
            {"rollback_digest": "latest"},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                prune_replaced.preview(registry, {**registry.intent, **changed})
        repeated = {**registry.intent, "replaced_digests": [_digest("b"), _digest("b"), _digest("c")]}
        self.assertEqual(prune_replaced.preview(registry, repeated)["delete_digests"], [_digest("b"), _digest("c")])

    def test_cli_json_partial_error_exit_and_secret_free_output(self):
        registry = _FakeRegistry()
        with tempfile.TemporaryDirectory(prefix="fetchly-cleanup-", dir="/tmp/kilo") as work:
            path = Path(work) / "intent.json"
            path.write_text(json.dumps(registry.intent), encoding="utf-8")
            for mode in ("preview", "prune"):
                output, errors = io.StringIO(), io.StringIO()
                if mode == "prune":
                    registry.delete_status = 403
                with (
                    mock.patch.object(prune_replaced, "login", return_value=registry),
                    mock.patch.dict("os.environ", {"IMAGE_NAME": registry.image}),
                    contextlib.redirect_stdout(output),
                    contextlib.redirect_stderr(errors),
                ):
                    self.assertEqual(prune_replaced.main(["x", mode, str(path)]), 0 if mode == "preview" else 1)
                self.assertIsInstance(json.loads(output.getvalue()), dict)
                self.assertNotIn("secret-pat", output.getvalue() + errors.getvalue())

    def test_registry_pagination_rejects_partial_foreign_loop_and_malformed_listing(self):
        good = {"name": "owner/fetchly", "tags": ["latest"]}
        next_link = '</v2/owner/fetchly/tags/list?n=100&last=latest>; rel="next"'
        cases = [
            [(500, {}, b"{}")],
            [(404, {}, b"{}")],
            [(200, {}, b"[]")],
            [(200, {}, b'{"name":"owner/fetchly","tags":null}')],
            [(200, {}, b'{"name":"foreign/fetchly","tags":["latest"]}')],
            [(200, {"Link": next_link}, json.dumps(good).encode()), (500, {}, b"{}")],
            [(200, {"Link": '<https://foreign/x>; rel="next"'}, json.dumps(good).encode())],
            [(200, {"Link": '</v2/owner/fetchly/tags/list?n=100>; rel="next"'}, json.dumps(good).encode())],
        ]
        for answers in cases:
            with self.subTest(answers=answers):
                registry = prune_replaced.Registry("owner/fetchly", "t")
                with (
                    mock.patch.object(registry, "_request", side_effect=answers),
                    self.assertRaises((RuntimeError, ValueError)),
                ):
                    registry.list_tags()
        registry = prune_replaced.Registry("owner/fetchly", "t")
        with mock.patch.object(
            registry,
            "_request",
            side_effect=[
                (200, {"Link": next_link}, json.dumps(good).encode()),
                (200, {}, b'{"name":"owner/fetchly","tags":["edge"]}'),
            ],
        ):
            self.assertEqual(registry.list_tags(), ["latest", "edge"])

    def test_referrers_unsupported_fallback_and_incomplete_page_fail(self):
        registry = prune_replaced.Registry("owner/fetchly", "t")
        with mock.patch.object(registry, "_request", return_value=(404, {}, b"{}")):
            self.assertEqual(registry.referrers(_digest("b")), [])
        page = {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.index.v1+json",
            "manifests": [_descriptor(_digest("f"))],
        }
        link = f'</v2/owner/fetchly/referrers/{_digest("b")}?n=100&last=x>; rel="next"'
        with (
            mock.patch.object(
                registry,
                "_request",
                side_effect=[
                    (200, {"Link": link}, json.dumps(page).encode()),
                    (404, {}, b"{}"),
                ],
            ),
            self.assertRaises(RuntimeError),
        ):
            registry.referrers(_digest("b"))

    def test_manifest_content_identity_and_response_size_are_validated(self):
        registry = prune_replaced.Registry("owner/fetchly", "t")
        with (
            mock.patch.object(
                registry,
                "_request",
                return_value=(
                    200,
                    {"Docker-Content-Digest": _digest("b")},
                    json.dumps(_manifest()).encode(),
                ),
            ),
            self.assertRaises(RuntimeError),
        ):
            registry.manifest(_digest("b"))
        response = mock.Mock()
        response.read.return_value = b"x" * (prune_replaced.MAX_BODY + 1)
        with self.assertRaises(RuntimeError):
            prune_replaced.read_body(response)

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
