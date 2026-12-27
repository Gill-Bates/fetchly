#!/usr/bin/env python3
#
# tests/test_release_publish.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Candidate verification, recorded replacement, push digest and GitHub release contracts."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import release_publish as rp
from release_meta import successful_gate

A = "sha256:" + "a" * 64
B = "sha256:" + "b" * 64
C = "sha256:" + "c" * 64
MATRIX = json.dumps(
    {
        "include": [
            {"arch": "amd64", "platform": "linux/amd64"},
            {"arch": "arm64", "platform": "linux/arm64"},
        ]
    }
)
INDEX = {
    "manifests": [
        {"digest": A, "platform": {"os": "linux", "architecture": "amd64"}},
        {"digest": B, "platform": {"os": "linux", "architecture": "arm64"}},
        {"digest": C, "platform": {"os": "unknown", "architecture": "unknown"}},
    ]
}


class FakeRegistry:
    """Maps references to digests, serves its index for raw inspects and records created tags."""

    def __init__(self, digests, index=INDEX):
        self.digests = dict(digests)
        self.index = index
        self.created = []

    def docker(self, *args):
        if "--dry-run" in args:
            return json.dumps(self.index)
        if args[:3] == ("buildx", "imagetools", "inspect"):
            if "--raw" in args:
                return json.dumps(self.index)
            ref = args[3]
            if ref not in self.digests:
                raise rp.NotFoundError("not found")
            return self.digests[ref] + "\n"
        if args[:3] == ("buildx", "imagetools", "create"):
            tag = args[args.index("--tag") + 1]
            sources = [arg for arg in args[args.index("--tag") + 2 :] if "@sha256:" in arg]
            if "--annotation" in args:
                annotations = dict(arg.removeprefix("index:").split("=", 1) for arg in args if arg.startswith("index:"))
                self.index = {**self.index, "annotations": annotations}
            # An index of several sources gets its own digest; a retag keeps the source digest.
            digest = C if len(sources) > 1 else sources[0].split("@")[1]
            self.created.append(tag)
            self.digests[tag] = digest
            return ""
        raise AssertionError(args)


# A successful main() appends to GITHUB_OUTPUT; inside CI that would write into the real job outputs.
@pytest.fixture(autouse=True)
def _no_job_outputs(monkeypatch):
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)


@pytest.fixture
def registry(monkeypatch):
    monkeypatch.setenv("MATRIX", MATRIX)
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setattr(rp, "registry_tags", dict)
    monkeypatch.setattr(rp, "replaced_graph", lambda _image, digest: [digest])

    def install(digests, tags, index=INDEX):
        fake = FakeRegistry(digests, index)
        monkeypatch.setattr(rp, "docker", fake.docker)
        return fake

    return install


def test_platforms_ignore_attestation_entries():
    assert rp.platforms_of(INDEX) == ["linux/amd64", "linux/arm64"]


def test_missing_platform_fails():
    entries = rp.matrix_entries(MATRIX)
    rp.require_platforms(INDEX, entries)
    with pytest.raises(rp.ToolError):
        rp.require_platforms({"manifests": INDEX["manifests"][:1]}, entries)


def publish(tmp_path, monkeypatch, version="1.6.2"):
    monkeypatch.setenv("VERSION", version)
    work = tmp_path / "w"
    work.mkdir(exist_ok=True)
    (work / "sources.txt").write_text(f"o/r@{A}\no/r@{B}\n")
    (work / "index.json").write_text(json.dumps(INDEX))
    args = rp.build_parser().parse_args(["publish", "--image", "o/r", "--work-dir", str(work)])
    return rp.run_publish(args)


def latest(version="1.6.2", digest=C):
    args = rp.build_parser().parse_args(
        ["promote", "--image", "o/r", "--version", version, "--digest", digest, "--candidate", "candidate-1.6.2-42"]
    )
    return rp.run_promote(args)


def test_publish_writes_and_verifies_only_the_candidate(registry, tmp_path, monkeypatch):
    fake = registry({}, [])
    assert publish(tmp_path, monkeypatch) == {"index_digest": C, "candidate_tag": "candidate-1.6.2-42"}
    assert fake.created == ["o/r:candidate-1.6.2-42"]
    assert "o/r:1.6.2" not in fake.digests


def test_promotion_refuses_concurrent_version_drift(registry, tmp_path, monkeypatch):
    fake = registry({"o/r:1.6.2": B}, ["1.6.2"])
    publish(tmp_path, monkeypatch)
    with pytest.raises(rp.ToolError, match="unexpected version state"):
        latest()
    assert fake.digests["o/r:1.6.2"] == B
    assert fake.created == ["o/r:candidate-1.6.2-42"]


def test_same_version_replacement_keeps_prewrite_evidence_through_partial_retry(registry, tmp_path, monkeypatch):
    fake = registry({"o/r:1.6.2": B, "o/r:latest": B}, [])
    monkeypatch.setattr(rp, "registry_tags", lambda: {"1.6.2": B, "latest": B})
    publish(tmp_path, monkeypatch)
    recorded = dict(fake.index["annotations"])
    original = rp.move_latest
    monkeypatch.setattr(rp, "move_latest", lambda *_args: (_ for _ in ()).throw(rp.ToolError("interrupted alias")))
    with pytest.raises(rp.ToolError, match="interrupted alias"):
        latest()
    assert fake.digests["o/r:1.6.2"] == C
    assert fake.digests["o/r:latest"] == B
    monkeypatch.setattr(rp, "move_latest", original)
    publish(tmp_path, monkeypatch)
    assert fake.index["annotations"] == recorded
    assert latest()["latest_published"] == "true"
    assert latest()["latest_published"] == "true"
    assert fake.created == ["o/r:candidate-1.6.2-42", "o/r:1.6.2", "o/r:latest"]
    assert recorded[rp.STATE_PREFIX + "previous-version"] == B
    assert recorded[rp.STATE_PREFIX + "replaced-digests"] == B


def test_replacement_intent_survives_failed_version_write(registry, tmp_path, monkeypatch):
    fake = registry({"o/r:1.6.2": B}, [])
    monkeypatch.setattr(rp, "registry_tags", lambda: {"1.6.2": B})
    publish(tmp_path, monkeypatch)
    monkeypatch.setattr(rp, "push_tag", lambda *_args: (_ for _ in ()).throw(rp.ToolError("interrupted version")))
    intent = tmp_path / "cleanup-intent.json"
    args = rp.build_parser().parse_args(
        [
            "promote",
            "--image",
            "o/r",
            "--version",
            "1.6.2",
            "--digest",
            C,
            "--candidate",
            "candidate-1.6.2-42",
            "--cleanup-intent",
            str(intent),
        ]
    )
    with pytest.raises(rp.ToolError, match="interrupted version"):
        rp.run_promote(args)
    assert json.loads(intent.read_text()) == {
        "image": "o/r",
        "version": "1.6.2",
        "candidate": "candidate-1.6.2-42",
        "index_digest": C,
        "replaced_digests": [B],
        "rollback_digest": "",
    }
    assert fake.digests["o/r:1.6.2"] == B


@pytest.mark.parametrize("drift", [None, A])
def test_recorded_version_disappearance_or_drift_fails_before_write(registry, tmp_path, monkeypatch, drift):
    fake = registry({"o/r:1.6.2": B}, [])
    monkeypatch.setattr(rp, "registry_tags", lambda: {"1.6.2": B})
    publish(tmp_path, monkeypatch)
    if drift:
        fake.digests["o/r:1.6.2"] = drift
    else:
        del fake.digests["o/r:1.6.2"]
    with pytest.raises(rp.ToolError, match="unexpected version state"):
        latest()
    assert fake.created == ["o/r:candidate-1.6.2-42"]


@pytest.mark.parametrize("target", ["candidate", "version", "latest"])
def test_drift_at_prewrite_recheck_never_overwrites_unknown_state(registry, tmp_path, monkeypatch, target):
    fake = registry({}, [])
    publish(tmp_path, monkeypatch)
    original = rp.existing_digest
    reads = 0

    def inspect(ref):
        nonlocal reads
        if ref == "o/r:1.6.2":
            reads += 1
            if reads == 2 and target == "candidate":
                fake.digests["o/r:candidate-1.6.2-42"] = B
            if reads == 2 and target == "version":
                fake.digests[ref] = B
        if ref == "o/r:latest" and reads >= 2 and target == "latest":
            fake.digests[ref] = B
        return original(ref)

    monkeypatch.setattr(rp, "existing_digest", inspect)
    with pytest.raises(rp.ToolError, match="changed before"):
        latest()
    assert fake.digests.get("o/r:latest") != C
    assert fake.created == ["o/r:candidate-1.6.2-42", *(["o/r:1.6.2"] if target == "latest" else [])]


@pytest.mark.parametrize("failure", ["missing", "descriptor", "schema", "none"])
def test_replaced_graph_captures_nested_manifests_or_fails_closed(monkeypatch, failure):
    index_type = "application/vnd.oci.image.index.v1+json"
    manifest_type = "application/vnd.oci.image.manifest.v1+json"
    graph = {
        A: {
            "schemaVersion": 2,
            "mediaType": index_type,
            "manifests": [
                {"digest": B, "size": 123, "mediaType": index_type},
            ],
        },
        B: {
            "schemaVersion": 2,
            "mediaType": index_type,
            "manifests": [
                {"digest": C, "size": 456, "mediaType": manifest_type},
            ],
        },
        C: {"schemaVersion": 2, "mediaType": manifest_type},
    }
    if failure == "descriptor":
        graph[B]["manifests"][0]["digest"] = "latest"
    if failure == "schema":
        graph[B]["schemaVersion"] = 1
    monkeypatch.setattr(rp, "read_index", lambda ref: graph[ref.split("@", 1)[1]])

    def inspect(ref):
        digest = ref.split("@", 1)[1]
        if failure == "missing" and digest == C:
            raise rp.NotFoundError("missing child")
        return digest

    monkeypatch.setattr(rp, "image_digest", inspect)
    if failure == "none":
        assert rp.replaced_graph("o/r", A) == [A, B, C]
    else:
        with pytest.raises(rp.ToolError):
            rp.replaced_graph("o/r", A)


def test_publish_fails_when_the_registry_copy_differs(registry, tmp_path, monkeypatch):
    registry({}, [], {"manifests": INDEX["manifests"][:2]})
    with pytest.raises(rp.ToolError, match="differs from the verified index"):
        publish(tmp_path, monkeypatch)


def test_publish_fails_on_a_missing_platform(registry, tmp_path, monkeypatch):
    short = {"manifests": INDEX["manifests"][:1]}
    registry({}, [], short)
    work = tmp_path / "w"
    work.mkdir()
    (work / "index.json").write_text(json.dumps(short))
    (work / "sources.txt").write_text(f"o/r@{A}\no/r@{B}\n")
    monkeypatch.setenv("VERSION", "1.6.2")
    args = rp.build_parser().parse_args(["publish", "--image", "o/r", "--work-dir", str(work)])
    with pytest.raises(rp.ToolError, match="index describes"):
        rp.run_publish(args)


def test_newest_release_moves_latest_and_rerun_changes_nothing(registry, tmp_path, monkeypatch):
    fake = registry({}, [])
    publish(tmp_path, monkeypatch)
    expected = {"latest_published": "true", "rollback_reference": "none"}
    assert latest() == expected
    assert latest() == expected
    publish(tmp_path, monkeypatch)
    assert fake.created == ["o/r:candidate-1.6.2-42", "o/r:1.6.2", "o/r:latest"]
    assert fake.digests["o/r:latest"] == C


def test_older_release_keeps_latest_from_fresh_listing(registry, tmp_path, monkeypatch):
    fake = registry({}, [])
    publish(tmp_path, monkeypatch)
    monkeypatch.setattr(rp, "registry_tags", lambda: {"1.7.0": B})
    fake.digests["o/r:latest"] = B
    assert latest() == {"latest_published": "false", "rollback_reference": "none"}
    assert fake.created == ["o/r:candidate-1.6.2-42", "o/r:1.6.2"]


def test_latest_needs_the_attested_candidate_digest(registry):
    fake = registry({"o/r:candidate-1.6.2-42": B}, [])
    with pytest.raises(rp.ToolError, match="no longer resolves"):
        latest()
    assert fake.created == []


def test_transient_inspect_error_never_moves_latest(registry, monkeypatch):
    fake = registry({"o/r:1.6.2": C}, [])
    original = fake.docker

    def flaky(*args):
        if args[:3] == ("buildx", "imagetools", "inspect"):
            raise rp.ToolError("docker buildx imagetools failed: i/o timeout")
        return original(*args)

    monkeypatch.setattr(rp, "docker", flaky)
    with pytest.raises(rp.ToolError, match="i/o timeout"):
        latest()
    assert fake.created == []


def test_unexpected_alias_fails_before_any_consumer_tag_changes(registry, tmp_path, monkeypatch):
    fake = registry({}, [])
    publish(tmp_path, monkeypatch)
    fake.digests["o/r:latest"] = B
    with pytest.raises(rp.ToolError, match="unexpected alias"):
        latest()
    assert fake.created == ["o/r:candidate-1.6.2-42"]


def test_candidate_retry_rejects_different_images(registry, tmp_path, monkeypatch):
    fake = registry({}, [])
    publish(tmp_path, monkeypatch)
    fake.index = {**fake.index, "manifests": INDEX["manifests"][:1]}
    with pytest.raises(rp.ToolError, match="differs from the verified index"):
        publish(tmp_path, monkeypatch)
    assert fake.created == ["o/r:candidate-1.6.2-42"]


def test_promotion_keeps_exact_rollback_and_rejects_missing_child(registry, tmp_path, monkeypatch):
    fake = registry({f"o/r@{B}": B, f"o/r@{A}": A, f"o/r@{C}": C, "o/r:latest": B}, [])
    monkeypatch.setattr(rp, "registry_tags", lambda: {"1.5.0": B, "latest": B})
    publish(tmp_path, monkeypatch)
    assert latest()["rollback_reference"] == f"o/r@{B}"
    assert fake.created == ["o/r:candidate-1.6.2-42", "o/r:1.6.2", "o/r:latest"]
    del fake.digests[f"o/r@{A}"]
    with pytest.raises(rp.ToolError):
        latest()
    assert len(fake.created) == 3


@pytest.mark.parametrize("version", ["1.2", "1.2.3.4", "1.2.3+metadata", "1.2.3\n"])
def test_release_admission_requires_the_common_triple_rule(version):
    assert rp.VERSION_RE.fullmatch(version) is None


def test_main_push_gate_uses_highest_exact_sha_run_across_pages():
    green = {
        "id": 1,
        "event": "push",
        "head_branch": "main",
        "head_sha": "a" * 64,
        "run_number": 1,
        "status": "completed",
        "conclusion": "success",
    }
    newer = {**green, "id": 2, "run_number": 2, "status": "in_progress"}
    with pytest.raises(ValueError, match="still running"):
        successful_gate([{"workflow_runs": [green]}, {"workflow_runs": [newer]}], "a" * 64)
    with pytest.raises(ValueError, match="did not succeed"):
        successful_gate([{"workflow_runs": [{**newer, "status": "completed", "conclusion": "failure"}]}], "a" * 64)
    with pytest.raises(ValueError, match="never ran"):
        successful_gate([{"workflow_runs": [{**green, "event": "pull_request"}]}], "a" * 64)
    assert successful_gate([{"workflow_runs": [green]}], "a" * 64) == green


def test_assemble_needs_every_digest(tmp_path, registry):
    registry({}, [])
    (tmp_path / "amd64").write_text(A)
    args = rp.build_parser().parse_args(
        ["assemble", "--image", "o/r", "--digests-dir", str(tmp_path),
         "--work-dir", str(tmp_path / "w")]
    )  # fmt: skip
    with pytest.raises(rp.ToolError, match="no valid image digest"):
        rp.run_assemble(args)


def push_fake(monkeypatch, local_id, output):
    calls = []

    def fake(*args, timeout=0):
        calls.append(args[0])
        if args[0] == "image":
            return local_id + "\n"
        return output

    monkeypatch.setattr(rp, "docker", fake)
    return calls


def push(tmp_path, expect=A):
    out = tmp_path / "digests" / "amd64"
    code = rp.main(["push", "--ref", "o/r:1.0-amd64", "--expect-id", expect, "--out", str(out)])
    return code, out


PUSHED = f"The push refers to repository [docker.io/o/r]\n1.0-amd64: digest: {B} size: 1234\n"


def test_push_records_the_digest_reported_by_the_push(monkeypatch, tmp_path):
    calls = push_fake(monkeypatch, A, PUSHED)
    code, out = push(tmp_path)
    assert code == 0
    assert out.read_text(encoding="utf-8") == B
    assert calls == ["image", "push"]


@pytest.mark.parametrize("output", ["no digest line\n", PUSHED + PUSHED.splitlines()[1].replace(B, C) + "\n"])
def test_push_without_exactly_one_digest_fails(monkeypatch, tmp_path, output):
    push_fake(monkeypatch, A, output)
    code, out = push(tmp_path)
    assert code == 1
    assert not out.exists()


def test_push_refuses_a_tag_moved_to_another_image(monkeypatch, tmp_path, capsys):
    calls = push_fake(monkeypatch, C, PUSHED)
    code, out = push(tmp_path, expect=A)
    assert code == 1
    captured = capsys.readouterr()
    assert "expected the scanned image" in captured.out + captured.err
    assert "push" not in calls
    assert not out.exists()


def test_writers_refuse_a_moving_tag_as_version(capsys):
    argv = ["promote", "--image", "o/r", "--version", "latest", "--digest", C, "--candidate", "candidate"]
    assert rp.main(argv) == 1
    assert "not a release version" in capsys.readouterr().err


INDEXED = {
    "manifests": [
        {"digest": A, "platform": {"os": "linux", "architecture": "amd64"}},
        {"digest": B, "platform": {"os": "linux", "architecture": "arm64"}},
        {"digest": "sha256:" + "9" * 64, "platform": {"os": "unknown", "architecture": "unknown"}},
    ]
}
EXPECTED = {"linux/amd64": A, "linux/arm64": B}


def test_index_children_must_carry_exactly_the_built_digests():
    rp.require_children(INDEXED, EXPECTED)
    swapped = {"linux/amd64": B, "linux/arm64": A}
    with pytest.raises(rp.ToolError, match="linux/amd64 has digest"):
        rp.require_children(INDEXED, swapped)


@pytest.mark.parametrize(
    ("manifests", "message"),
    [
        (INDEXED["manifests"][:1], "missing platform linux/arm64"),
        (
            [*INDEXED["manifests"], {"digest": C, "platform": {"os": "linux", "architecture": "s390x"}}],
            "unexpected platform linux/s390x",
        ),
        (
            [*INDEXED["manifests"], {"digest": A, "platform": {"os": "linux", "architecture": "amd64"}}],
            "duplicate platform linux/amd64",
        ),
    ],
)
def test_index_with_a_wrong_platform_set_fails(manifests, message):
    with pytest.raises(rp.ToolError, match=message):
        rp.require_children({"manifests": manifests}, EXPECTED)


def assemble_args(tmp_path):
    return rp.build_parser().parse_args(
        ["assemble", "--image", "o/r", "--digests-dir", str(tmp_path), "--work-dir", str(tmp_path / "w")]
    )


def test_assemble_checks_the_dry_run_index_against_the_digest_files(tmp_path, registry):
    registry({}, [], index=INDEXED)
    (tmp_path / "amd64").write_text(A)
    (tmp_path / "arm64").write_text(B)
    rp.run_assemble(assemble_args(tmp_path))
    assert (tmp_path / "w" / "sources.txt").read_text().split() == [f"o/r@{A}", f"o/r@{B}"]


def test_assemble_refuses_one_digest_for_both_platforms(tmp_path, registry):
    registry({}, [], index=INDEXED)
    (tmp_path / "amd64").write_text(A)
    (tmp_path / "arm64").write_text(A)
    with pytest.raises(rp.ToolError, match="same digest"):
        rp.run_assemble(assemble_args(tmp_path))


def github_release(tmp_path, **options):
    module = Path(__file__).resolve().parents[1] / ".github/scripts/release_publish.mjs"
    harness = r"""
const {pathToFileURL} = require('node:url');
const fs = require('node:fs');
const crypto = require('node:crypto');
const options = JSON.parse(process.argv[3]);
const calls = [];
const releases = [];
const digest = data => 'sha256:' + crypto.createHash('sha256').update(data).digest('hex');
let nextAsset = 10;
let nextRelease = 2;
let step = 0;
const asset = (name, data) => ({id: nextAsset++, name, data, size: data.length,
  state: 'uploaded', digest: options.noDigest ? null : digest(data)});
const expected = () => ['amd64', 'arm64'].map(arch => asset('trivy-' + arch + '.json',
  fs.readFileSync('trivy-reports/trivy-findings-' + arch + '/trivy-' + arch + '.json')));
if (options.old !== false) releases.push({id: 1, tag_name: 'v1.6.2', draft: false,
  name: 'fetchly 1.6.2', body: 'stale notes', prerelease: false,
  immutable: options.immutable || false, assets: expected().map(a => ({...a, data: Buffer.from('old'),
    size: 3, digest: digest(Buffer.from('old'))}))});
if (options.multiple) {
  const tag = options.multiple === 'staged' ? 'fetchly-release-staging-v1.6.2' : 'v1.6.2';
  releases.push({id: 80, tag_name: tag, draft: true, assets: []},
    {id: 81, tag_name: tag, draft: true, assets: []});
}
if (options.prerelease) releases.push({id: 90, tag_name: 'v1.6.2-rebuild',
  draft: options.prerelease === 'draft', prerelease: true, body: 'legitimate prerelease',
  assets: [asset('release.json', Buffer.from('prerelease report'))]});
if (options.foreignDraft) {
  const marker = {owner: 'o', repo: 'r', image: options.foreignDraft === 'image' ? 'o/other' : 'o/r',
    version: options.foreignDraft === 'version' ? '1.7.0' : '1.6.2', run: '1'};
  releases.push({id: 80, tag_name: 'fetchly-release-staging-v1.6.2', draft: true,
    body: options.foreignDraft === 'missing' ? 'foreign draft' :
      '\n<!-- fetchly-release-owner:' + JSON.stringify(marker) + ' -->', assets: expected()});
}
const find = id => releases.find(r => r.id === id);
const api = {
  listReleases: () => {}, listReleaseAssets: () => {},
  createRelease: async args => {
    calls.push(['create', args.tag_name, args.make_latest]);
    if (options.createFails) throw new Error('creation refused');
    if (releases.some(r => r.tag_name === args.tag_name)) throw new Error('duplicate release tag');
    const r = {...args, id: options.idCollision ? 1 : nextRelease++, assets: []};
    releases.push(r);
    return {data: structuredClone(r)};
  },
  uploadReleaseAsset: async args => {
    calls.push(['upload', args.name]);
    if (options.partial && step === 0 && args.name === 'trivy-arm64.json') {
      find(args.release_id).assets.push({...asset(args.name, Buffer.alloc(0)), state: 'starter'});
      throw new Error('partial upload');
    }
    const a = asset(args.name, Buffer.from(args.data));
    if (options.corrupt && step === 0) {
      a.data = Buffer.from('X'.repeat(a.size));
      if (options.corrupt === 'digest') a.digest = digest(a.data);
    }
    find(args.release_id).assets.push(a);
    if (options.extra && step === 0 && args.name === 'trivy-arm64.json') {
      find(args.release_id).assets.push(asset('unexpected.json', Buffer.from('{}')));
    }
    return {data: structuredClone(a)};
  },
  getReleaseAsset: async args => {
    calls.push(['download', args.asset_id, args.headers.accept]);
    if (options.downloadFails && step === 0) throw new Error('download unavailable');
    const a = releases.flatMap(r => r.assets).find(a => a.id === args.asset_id);
    return {data: Uint8Array.from(a.data).buffer};
  },
  deleteReleaseAsset: async args => {
    calls.push(['deleteAsset', args.asset_id]);
    for (const r of releases) r.assets = r.assets.filter(a => a.id !== args.asset_id);
  },
  deleteRelease: async args => {
    calls.push(['delete', args.release_id]);
    releases.splice(releases.findIndex(r => r.id === args.release_id), 1);
  },
  updateRelease: async args => {
    calls.push(['update', args.release_id, args.draft, args.make_latest]);
    if (options.publishFails && step === 0 && args.draft === false) throw new Error('publish unavailable');
    const r = find(args.release_id);
    Object.assign(r, args);
    return {data: structuredClone(r)};
  }
};
let listings = 0;
const github = {rest: {repos: api}, paginate: async (method, args) => {
  if (method === api.listReleases) {
    calls.push(['list']);
    listings++;
    if (options.drift && listings === 2) find(1).body = 'concurrent change';
    if (options.assetDrift && listings === 2) {
      const r = find(2);
      if (options.assetDrift === 'missing') r.assets.pop();
      if (options.assetDrift === 'extra') r.assets.push(asset('foreign.json', Buffer.from('{}')));
      if (options.assetDrift === 'replaced') r.assets[0] = asset(r.assets[0].name, r.assets[0].data);
      if (options.assetDrift === 'bytes') r.assets[0].data = Buffer.from('X'.repeat(r.assets[0].size));
    }
    return structuredClone(releases);
  }
  if (method === api.listReleaseAssets) {
    calls.push(['assets', args.release_id]);
    return structuredClone(find(args.release_id).assets);
  }
  throw new Error('unexpected read');
}};
const core = {setFailed: message => calls.push(['failed', message])};
const context = {repo: {owner: 'o', repo: 'r'}, runId: 1};
import(pathToFileURL(process.argv[2]).href)
  .then(async ({default: publishRelease}) => {
    const outcomes = [];
    for (step = 0; step < (options.runs || 1); step++) {
      if (options.newRun) context.runId = step + 1;
      const start = calls.length;
      let error = null;
      try { await publishRelease({github, core, context, env: process.env}); }
      catch (e) { error = e.message; }
      outcomes.push({calls: calls.slice(start), releases: structuredClone(releases), error});
      if (options.bodyOnly && step === 0) find(2).body = 'stale notes';
      if (options.bytesOnly && step === 0) {
        const a = find(2).assets[0];
        a.data = Buffer.from('X'.repeat(a.size)); a.digest = digest(a.data);
      }
    }
    process.stdout.write(JSON.stringify(outcomes));
  });
"""
    (tmp_path / "digests").mkdir(exist_ok=True)
    for arch in ("amd64", "arm64"):
        (tmp_path / "digests" / arch).write_text(A)
        reports = tmp_path / "trivy-reports" / f"trivy-findings-{arch}"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / f"trivy-{arch}.json").write_text(json.dumps({"architecture": arch, "current": True}))
        status = "unknown" if options.get("badVerdict") and arch == "arm64" else "\u2705 PASS"
        (reports / f"trivy-{arch}.status").write_text(status)
    runner = tmp_path / "release-harness.cjs"
    runner.write_text(harness)
    result = subprocess.run(
        ["node", str(runner), str(module), json.dumps(options)],
        cwd=tmp_path,
        env={
            "PATH": os.environ["PATH"],
            "VERSION": "1.6.2",
            "IMAGE_NAME": "o/r",
            "LATEST_PUBLISHED": "false",
            "ROLLBACK_REFERENCE": "none",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHON": sys.executable,
            "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
        },
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.splitlines()[-1])


@pytest.mark.parametrize("no_digest", [False, True])
def test_github_release_replaces_verified_content_then_rerun_is_read_only(tmp_path, no_digest):
    first, second = github_release(tmp_path, noDigest=no_digest, runs=2)
    kinds = [call[0] for call in first["calls"]]
    assert first["error"] is None
    assert kinds.index("create") < kinds.index("upload") < kinds.index("download") < kinds.index("delete")
    assert kinds[-1] == "update"
    assert first["calls"][-1] == ["update", 2, False, "false"]
    assert next(call for call in first["calls"] if call[0] == "create") == [
        "create",
        "fetchly-release-staging-v1.6.2",
        None,
    ]
    assert len(first["releases"]) == 1
    release = first["releases"][0]
    assert release["id"] == 2 and not release["draft"] and release["tag_name"] == "v1.6.2"
    assert "actions/runs/1" in release["body"] and "stale notes" not in release["body"]
    assert sorted(a["name"] for a in release["assets"]) == ["trivy-amd64.json", "trivy-arm64.json"]
    for held in release["assets"]:
        data = bytes(held["data"].values())
        assert json.loads(data)["current"] is True
    assert second["error"] is None
    assert all(call[0] in {"list", "assets", "download"} for call in second["calls"])
    assert second["releases"] == first["releases"]


@pytest.mark.parametrize("failure", ["partial", "extra", "downloadFails", "badVerdict", "corrupt", "corruptDigest"])
def test_github_release_failed_reports_retain_old_release_and_resumable_draft(tmp_path, failure):
    value = "bytes" if failure == "corrupt" else True
    if failure == "corruptDigest":
        failure, value = "corrupt", "digest"
    outcomes = github_release(tmp_path, **{failure: value}, runs=1 if failure == "badVerdict" else 2)
    first = outcomes[0]
    assert not any(call[0] == "delete" or (call[0] == "update" and call[2] is False) for call in first["calls"])
    assert next(r for r in first["releases"] if r["id"] == 1)["body"] == "stale notes"
    assert next(r for r in first["releases"] if r["id"] == 2)["draft"]
    assert first["error"] or any(call[0] == "failed" for call in first["calls"])
    if len(outcomes) > 1:
        second = outcomes[1]
        assert second["error"] is None and len(second["releases"]) == 1
        assert second["releases"][0]["id"] == 2 and not second["releases"][0]["draft"]
        assert not any(call[0] == "create" for call in second["calls"])


@pytest.mark.parametrize("change", ["bodyOnly", "bytesOnly"])
def test_github_release_same_names_do_not_hide_stale_body_or_report_bytes(tmp_path, change):
    _, second = github_release(tmp_path, old=False, runs=2, **{change: True})
    assert second["error"] is None
    assert any(call[0] == "create" and call[1] == "fetchly-release-staging-v1.6.2" for call in second["calls"])
    assert len(second["releases"]) == 1 and second["releases"][0]["id"] == 3


@pytest.mark.parametrize("multiple", ["original", "staged"])
def test_github_release_ambiguous_releases_fail_before_mutation(tmp_path, multiple):
    result = github_release(tmp_path, multiple=multiple)[0]
    assert "Multiple releases" in result["error"]
    assert result["calls"] == [["list"]]


@pytest.mark.parametrize("failure", ["createFails", "immutable", "drift"])
def test_github_release_replacement_conflicts_never_delete_old_release(tmp_path, failure):
    result = github_release(tmp_path, **{failure: True})[0]
    assert result["error"]
    assert not any(call[0] == "delete" for call in result["calls"])
    assert any(r["id"] == 1 and not r["draft"] for r in result["releases"])


def test_github_release_publish_failure_resumes_verified_draft_without_old_release(tmp_path):
    first, second, third = github_release(tmp_path, publishFails=True, runs=3)
    assert first["error"] == "publish unavailable"
    assert len(first["releases"]) == 1 and first["releases"][0]["draft"]
    assert first["releases"][0]["tag_name"] == "fetchly-release-staging-v1.6.2"
    assert second["error"] is None and not second["releases"][0]["draft"]
    assert not any(call[0] in {"create", "upload", "delete"} for call in second["calls"])
    assert all(call[0] in {"list", "assets", "download"} for call in third["calls"])


@pytest.mark.parametrize("state", ["published", "draft"])
def test_github_release_staging_never_takes_over_legitimate_rebuild_prerelease(tmp_path, state):
    first, second = github_release(tmp_path, prerelease=state, runs=2)
    assert first["error"] is None and second["error"] is None
    held = next(r for r in first["releases"] if r["id"] == 90)
    assert held["body"] == "legitimate prerelease" and held["draft"] == (state == "draft")
    assert next(r for r in second["releases"] if r["id"] == 90) == held
    assert any(r["tag_name"] == "v1.6.2" and not r["draft"] for r in first["releases"])
    assert not any(call[0] in {"delete", "update"} and call[1] == 90 for call in first["calls"])


@pytest.mark.parametrize("ownership", ["missing", "image", "version"])
def test_github_release_foreign_staged_draft_fails_before_any_mutation(tmp_path, ownership):
    result = github_release(tmp_path, foreignDraft=ownership)[0]
    assert "ownership is not verified" in result["error"]
    assert result["calls"] == [["list"]]
    assert len(result["releases"]) == 2


@pytest.mark.parametrize("drift", ["missing", "extra", "replaced", "bytes"])
def test_github_release_fresh_draft_asset_drift_keeps_previous_release(tmp_path, drift):
    result = github_release(tmp_path, assetDrift=drift)[0]
    assert "changed during staging" in result["error"]
    assert not any(call[0] == "delete" or (call[0] == "update" and call[2] is False) for call in result["calls"])
    assert next(r for r in result["releases"] if r["id"] == 1)["body"] == "stale notes"
    assert next(r for r in result["releases"] if r["id"] == 2)["draft"]


def test_github_release_owned_partial_draft_resumes_in_new_run(tmp_path):
    first, second = github_release(tmp_path, partial=True, newRun=True, runs=2)
    assert next(r for r in first["releases"] if r["id"] == 1)["body"] == "stale notes"
    assert second["error"] is None and len(second["releases"]) == 1
    assert second["releases"][0]["id"] == 2 and not second["releases"][0]["draft"]
    assert "actions/runs/2" in second["releases"][0]["body"]
    assert not any(call[0] == "create" for call in second["calls"])


def test_github_release_created_draft_cannot_reuse_published_release_identity(tmp_path):
    result = github_release(tmp_path, idCollision=True)[0]
    assert "not the expected draft" in result["error"]
    assert not any(call[0] in {"upload", "deleteAsset", "delete", "update"} for call in result["calls"])


@pytest.mark.parametrize("state", ["equal", "different", "missing"])
def test_toolchain_admission_requires_equal_versions_and_complete_architectures(tmp_path, monkeypatch, state):
    script = Path(__file__).resolve().parents[1] / ".github/scripts/release-compare-toolchains.py"
    spec = importlib.util.spec_from_file_location("compare_toolchains", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "toolchain").mkdir()
    (tmp_path / "digests").mkdir()
    for arch in ("amd64", "arm64"):
        (tmp_path / "digests" / arch).write_text(A)
        if state == "missing" and arch == "arm64":
            continue
        value = "2.0.1" if state == "different" and arch == "arm64" else "2.0.0"
        (tmp_path / "toolchain" / f"{arch}.txt").write_text(f"fetchly={value}\n")
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    assert module.main() == (0 if state == "equal" else 1)


@pytest.mark.parametrize("status", [204, 404, 403])
def test_fragment_cleanup_deletes_only_declared_tags_and_reports_failures(tmp_path, monkeypatch, status):
    script = Path(__file__).resolve().parents[1] / ".github/scripts/release-clean-fragments.py"
    spec = importlib.util.spec_from_file_location("clean_fragments", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "intents").mkdir()
    (tmp_path / "intents/amd64").write_text("amd64")
    for key, value in {
        "RUNNER_TEMP": str(tmp_path),
        "VERSION": "2.0.0",
        "REPOSITORY": "fetchly",
        "DOCKERHUB_USERNAME": "owner",
        "DOCKERHUB_TOKEN": "test-token",
        "INTENT_DOWNLOAD_OUTCOME": "success",
    }.items():
        monkeypatch.setenv(key, value)
    calls = []
    monkeypatch.setattr(module, "login", lambda *_args: "test-jwt")
    monkeypatch.setattr(module, "request", lambda *args: (calls.append(args) or status, b""))
    assert module.main() == (1 if status == 403 else 0)
    assert calls == [
        ("DELETE", "https://hub.docker.com/v2/namespaces/owner/repositories/fetchly/tags/2.0.0-amd64", "test-jwt")
    ]
    calls.clear()
    monkeypatch.setenv("INTENT_DOWNLOAD_OUTCOME", "failure")
    assert module.main() == 1
    assert calls == []
