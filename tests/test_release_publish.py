#!/usr/bin/env python3
#
# tests/test_release_publish.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Index verification, push digest, version-tag replacement and latest rules of .github/scripts/release_publish.py."""

import json
import os
import subprocess
from itertools import takewhile
from pathlib import Path

import pytest
import release_publish as rp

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
        {"platform": {"os": "linux", "architecture": "amd64"}},
        {"platform": {"os": "linux", "architecture": "arm64"}},
        {"platform": {"os": "unknown", "architecture": "unknown"}},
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
            sources = args[args.index("--tag") + 2 :]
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


def latest(version="1.6.2", digest=C, newest="true"):
    args = rp.build_parser().parse_args(
        ["latest", "--image", "o/r", "--version", version, "--digest", digest, "--is-newest", newest]
    )
    return rp.run_latest(args)


def test_publish_writes_and_verifies_the_version_tag(registry, tmp_path, monkeypatch):
    fake = registry({}, [])
    assert publish(tmp_path, monkeypatch) == {"index_digest": C}
    assert fake.created == ["o/r:1.6.2"]


def test_publish_replaces_an_existing_version_tag(registry, tmp_path, monkeypatch, capsys):
    fake = registry({"o/r:1.6.2": B}, ["1.6.2"])
    assert publish(tmp_path, monkeypatch) == {"index_digest": C}
    assert fake.digests["o/r:1.6.2"] == C
    assert f"Replaced o/r:1.6.2: {B} -> {C}" in capsys.readouterr().err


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


def test_newest_release_moves_latest(registry):
    fake = registry({"o/r:1.6.2": C}, [])
    assert latest() == {"latest_published": "true"}
    assert fake.created == ["o/r:latest"]
    assert fake.digests["o/r:latest"] == C


def test_older_release_keeps_latest(registry):
    fake = registry({"o/r:1.6.2": C}, [])
    assert latest(newest="false") == {"latest_published": "false"}
    assert fake.created == []


def test_latest_needs_the_verified_version_digest(registry):
    fake = registry({"o/r:1.6.2": B}, ["1.6.2"])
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
    argv = ["latest", "--image", "o/r", "--version", "latest", "--digest", C, "--is-newest", "true"]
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


@pytest.mark.parametrize("draft,complete", [(False, True), (False, False), (True, False)])
def test_github_release_rerun_preserves_published_release(tmp_path, draft, complete):
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/docker-build.yml"
    block = workflow.read_text().split("      - name: Replace GitHub Release\n", 1)[1]
    block = block.split("          script: |\n", 1)[1]
    source = "\n".join(
        line[12:] for line in takewhile(lambda line: not line.strip() or line.startswith(" " * 12), block.splitlines())
    )
    harness = r"""
const fs = require('node:fs');
const source = fs.readFileSync(process.argv[2], 'utf8');
const draft = process.argv[3] === 'true';
const complete = process.argv[4] === 'true';
const calls = [];
const api = {};
for (const method of ['listReleases', 'listReleaseAssets', 'deleteRelease', 'createRelease',
    'uploadReleaseAsset', 'updateRelease']) {
  api[method] = async () => {
    calls.push(method);
    if (method === 'createRelease') return {data: {id: 2}};
    if (method === 'uploadReleaseAsset') throw new Error('partial upload');
    return {};
  };
}
const github = {rest: {repos: api}, paginate: async (method) => {
  if (method === api.listReleases) return [{id: 1, tag_name: 'v1.6.2', draft}];
  if (method === api.listReleaseAssets) return complete ? [{name: 'trivy-amd64.json'}] : [];
  throw new Error('unexpected read');
}};
const core = {setFailed: () => calls.push('failed'), error: () => {}, info: () => {}};
const context = {repo: {owner: 'o', repo: 'r'}, runId: 1};
const AsyncFunction = Object.getPrototypeOf(async function() {}).constructor;
new AsyncFunction('require', 'github', 'core', 'context', source)(require, github, core, context)
  .then(() => process.stdout.write(JSON.stringify(calls)));
"""
    (tmp_path / "digests").mkdir()
    (tmp_path / "digests/amd64").write_text(A)
    reports = tmp_path / "trivy-reports/trivy-findings-amd64"
    reports.mkdir(parents=True)
    (reports / "trivy-amd64.json").write_text("{}")
    (reports / "trivy-amd64.status").write_text("\u2705 PASS")
    (tmp_path / "release-body.js").write_text(source)
    runner = tmp_path / "release-harness.cjs"
    runner.write_text(harness)
    result = subprocess.run(
        ["node", str(runner), str(tmp_path / "release-body.js"), str(draft).lower(), str(complete).lower()],
        cwd=tmp_path,
        env={"PATH": os.environ["PATH"], "VERSION": "1.6.2", "IMAGE_NAME": "o/r"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    calls = json.loads(result.stdout.splitlines()[-1])
    if not draft:
        assert "deleteRelease" not in calls
        assert "createRelease" not in calls
        assert "uploadReleaseAsset" not in calls
        assert "updateRelease" not in calls
        assert ("failed" in calls) == (not complete)
    else:
        assert "deleteRelease" in calls
        assert "createRelease" in calls
        assert "uploadReleaseAsset" in calls
        assert "failed" in calls
        assert "updateRelease" not in calls
