#!/usr/bin/env python3
#
# .github/scripts/release_publish.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Verify checked images, publish a candidate, and promote it after attestation."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from ci_output import REPO_URL, log, print_header, write_outputs
from release_tags import PruneError, decide_latest, fresh_tags, key
from release_version import VERSION_RE

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
REPO_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*$")
STATE_PREFIX = "io.fetchly.release."
ARCH_RE = re.compile(r"^[a-z0-9]+$")
DOCKER_TIMEOUT_SECONDS = 300
PUSH_TIMEOUT_SECONDS = 1800
MAX_REPLACED_MANIFESTS = 512
INDEX_TYPES = {"application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json"}
MANIFEST_TYPES = {"application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"}
# Local ID: config digest with the classic image store, manifest or index digest with containerd.
IMAGE_ID_RE = DIGEST_RE
PUSH_DIGEST_RE = re.compile(r"^\S+: digest: (sha256:[0-9a-f]{64}) size: \d+\s*$", re.MULTILINE)


class ToolError(Exception):
    """A failure that ends the run with exit code 1."""


class NotFoundError(ToolError):
    """The registry reports that a reference does not exist."""


def docker(*args: str, timeout: int = DOCKER_TIMEOUT_SECONDS) -> str:
    """Run docker and return stdout; a failure is a ToolError with docker's message."""
    executable = shutil.which("docker")
    if executable is None:
        raise ToolError("docker is not installed")
    try:
        result = subprocess.run(
            [executable, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ToolError(f"docker {args[0]} failed: {exc}") from exc
    if result.returncode != 0:
        message = f"docker {' '.join(args[:3])} failed: {result.stderr.strip()}"
        if "not found" in result.stderr.lower():
            raise NotFoundError(message)
        raise ToolError(message)
    return result.stdout


def image_digest(ref: str) -> str:
    """Return the digest the registry reports for a reference."""
    digest = docker("buildx", "imagetools", "inspect", ref, "--format", "{{.Manifest.Digest}}").strip()
    if not DIGEST_RE.match(digest):
        raise ToolError(f"unexpected digest for {ref}: '{digest}'")
    return digest


def existing_digest(ref: str) -> str | None:
    """Return the digest of a reference, or None only when the registry says it is absent."""
    try:
        return image_digest(ref)
    except NotFoundError:
        return None


def read_index(ref: str) -> dict[str, Any]:
    """Read the raw index document of a reference from the registry."""
    raw = docker("buildx", "imagetools", "inspect", "--raw", ref)
    try:
        index = json.loads(raw)
    except ValueError as exc:
        raise ToolError(f"{ref} did not return a JSON document: {exc}") from exc
    if not isinstance(index, dict):
        raise ToolError(f"{ref} did not return an index object")
    return index


def matrix_entries(matrix_json: str) -> list[dict[str, str]]:
    try:
        entries = json.loads(matrix_json)["include"]
        if not entries:
            raise ValueError("empty matrix")
        return [{"arch": str(e["arch"]), "platform": str(e["platform"])} for e in entries]
    except (ValueError, KeyError, TypeError) as exc:
        raise ToolError(f"MATRIX is not a valid build matrix: {exc}") from exc


def _platform_manifests(index: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    """Return (arch, os/arch, manifest) per platform child; attestation entries (unknown) are skipped."""
    children = []
    for manifest in index.get("manifests") or []:
        spec = manifest.get("platform") or {}
        arch = spec.get("architecture")
        if arch and arch != "unknown":
            children.append((arch, f"{spec.get('os')}/{arch}", manifest))
    return children


def platforms_of(index: dict[str, Any]) -> list[str]:
    """List os/arch of an index; attestation entries (unknown/unknown) are ignored."""
    return sorted(name for _, name, _ in _platform_manifests(index))


def require_platforms(index: dict[str, Any], entries: list[dict[str, str]]) -> None:
    expected = sorted(e["platform"] for e in entries)
    actual = platforms_of(index)
    if expected != actual:
        raise ToolError(f"index describes {actual or 'no platform'}, expected {expected}")


def require_children(index: dict[str, Any], expected: dict[str, str]) -> None:
    """Every expected platform appears exactly once with exactly its digest, and nothing else does."""
    found: dict[str, list[str]] = {}
    for _, name, manifest in _platform_manifests(index):
        found.setdefault(name, []).append(str(manifest.get("digest", "")))
    problems = [f"unexpected platform {name}" for name in sorted(found.keys() - expected.keys())]
    problems += [f"missing platform {name}" for name in sorted(expected.keys() - found.keys())]
    for name in sorted(found.keys() & expected.keys()):
        if len(found[name]) > 1:
            problems.append(f"duplicate platform {name}")
        elif found[name][0] != expected[name]:
            problems.append(f"{name} has digest {found[name][0]}, expected {expected[name]}")
    if problems:
        raise ToolError("index does not match the built images: " + "; ".join(problems))


def local_image_id(ref: str) -> str:
    """Return the ID the local daemon reports for a reference."""
    image_id = docker("image", "inspect", "--format", "{{.Id}}", ref).strip()
    if not IMAGE_ID_RE.match(image_id):
        raise ToolError(f"unexpected image ID for {ref}: '{image_id}'")
    return image_id


def push_digest(output: str) -> str:
    """Return the one digest a docker push reports; none or several is an error."""
    found = PUSH_DIGEST_RE.findall(output)
    if len(found) != 1:
        raise ToolError(f"push reported {len(found)} digests, expected exactly one")
    return found[0]


def run_image_id(args: argparse.Namespace) -> dict[str, str]:
    image_id = local_image_id(args.ref)
    log("info", f"{args.ref} -> {image_id}")
    return {"image_id": image_id}


def run_push(args: argparse.Namespace) -> dict[str, str]:
    """Push the scanned image and record the digest of this push, not a tag lookup."""
    if not IMAGE_ID_RE.match(args.expect_id):
        raise ToolError(f"'{args.expect_id}' is not an image ID")
    current = local_image_id(args.ref)
    if current != args.expect_id:
        raise ToolError(f"{args.ref} is {current}, expected the scanned image {args.expect_id}")
    digest = push_digest(docker("push", args.ref, timeout=PUSH_TIMEOUT_SECONDS))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(digest, encoding="utf-8")
    log("info", f"Pushed {args.ref} (image {current}) -> {digest}")
    return {}


def run_assemble(args: argparse.Namespace) -> dict[str, str]:
    entries = matrix_entries(os.environ.get("MATRIX", ""))
    sources = []
    expected: dict[str, str] = {}
    for entry in entries:
        if not ARCH_RE.match(entry["arch"]):
            raise ToolError(f"'{entry['arch']}' is not an architecture name")
        file = Path(args.digests_dir) / entry["arch"]
        digest = file.read_text(encoding="utf-8").strip() if file.is_file() else ""
        if not DIGEST_RE.match(digest):
            raise ToolError(f"no valid image digest for {entry['platform']}")
        sources.append(f"{args.image}@{digest}")
        expected[entry["platform"]] = digest
        log("info", f"  {entry['platform']}  {digest}")
    # The index is built with --dry-run first, so nothing public changes before the check.
    index = json.loads(docker("buildx", "imagetools", "create", "--dry-run", *sources))
    if len(set(expected.values())) != len(expected):
        raise ToolError("the build jobs published the same digest for several platforms")
    require_children(index, expected)
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)
    (work / "sources.txt").write_text("\n".join(sources) + "\n", encoding="utf-8")
    (work / "index.json").write_text(json.dumps(index), encoding="utf-8")
    log("info", f"OK: index describes {' '.join(platforms_of(index))}")
    return {}


def run_publish(args: argparse.Namespace) -> dict[str, str]:
    """Publish only the run's candidate; its annotations retain the pre-write rollback state."""
    version = os.environ.get("VERSION", "")
    if not VERSION_RE.match(version):
        raise ToolError(f"VERSION '{version}' is not a release version")
    entries = matrix_entries(os.environ.get("MATRIX", ""))
    work = Path(args.work_dir)
    sources = work.joinpath("sources.txt").read_text(encoding="utf-8").split()
    verified = json.loads(work.joinpath("index.json").read_text(encoding="utf-8"))
    require_platforms(verified, entries)
    expected = {entry["platform"]: source.rsplit("@", 1)[-1] for entry, source in zip(entries, sources, strict=True)}
    if any(not DIGEST_RE.fullmatch(digest) for digest in expected.values()):
        raise ToolError("candidate sources contain an invalid digest")
    require_children(verified, expected)
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not re.fullmatch(r"[0-9]+", run_id):
        raise ToolError("GITHUB_RUN_ID must identify the release run")
    candidate = f"candidate-{version}-{run_id}"
    if len(candidate) > 128:
        raise ToolError("candidate tag exceeds the registry tag limit")
    ref = f"{args.image}:{candidate}"
    if existing_digest(ref) is None:
        tags = registry_tags()
        previous = previous_release(version, tags)
        alias = tags.get("latest") or ""
        published_version = tags.get(version)
        replaced = replaced_graph(args.image, published_version) if published_version else []
        known_aliases = {previous, published_version, ""}
        if decide_latest(version, tags)[0] and alias not in known_aliases:
            raise ToolError("latest does not name the previous or current release")
        if previous:
            require_rollback(args.image, previous)
        annotations = {
            f"{STATE_PREFIX}version": version,
            f"{STATE_PREFIX}previous-digest": previous,
            f"{STATE_PREFIX}previous-latest": alias,
            f"{STATE_PREFIX}previous-version": published_version or "",
            f"{STATE_PREFIX}replaced-digests": ",".join(replaced),
        }
        options = [item for name, value in annotations.items() for item in ("--annotation", f"index:{name}={value}")]
        docker("buildx", "imagetools", "create", "--tag", ref, *options, *sources)
    published = read_index(ref)
    annotations = published.get("annotations", {})
    if annotations.get(f"{STATE_PREFIX}version") != version:
        raise ToolError("candidate has no matching release state")
    restored = {**published, "annotations": {k: v for k, v in annotations.items() if not k.startswith(STATE_PREFIX)}}
    if not restored["annotations"] and "annotations" not in verified:
        del restored["annotations"]
    if restored != verified:
        raise ToolError(f"{ref} differs from the verified index")
    require_children(published, expected)
    digest = image_digest(ref)
    log("info", f"Verified candidate {ref} -> {digest}")
    return {"index_digest": digest, "candidate_tag": candidate}


def registry_tags() -> dict[str, str]:
    return fresh_tags(os.environ["DOCKERHUB_USERNAME"], os.environ["DOCKERHUB_TOKEN"])[2]


def previous_release(version: str, tags: dict[str, str]) -> str:
    eligible = [tag for tag in tags if (order := key(tag)) is not None and order < key(version) and "-" not in tag]
    if not eligible:
        return ""
    digest = tags[max(eligible, key=key)]
    if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
        raise ToolError("previous release has no valid index digest")
    return digest


def require_rollback(image: str, digest: str) -> None:
    if not DIGEST_RE.fullmatch(digest) or image_digest(f"{image}@{digest}") != digest:
        raise ToolError("rollback index cannot be verified")
    children = read_index(f"{image}@{digest}").get("manifests")
    if not isinstance(children, list) or not children:
        raise ToolError("rollback target is not an index")
    for child in children:
        child_digest = child.get("digest", "")
        if not DIGEST_RE.fullmatch(child_digest) or image_digest(f"{image}@{child_digest}") != child_digest:
            raise ToolError("rollback index has an unavailable child")


def replaced_graph(image: str, digest: str) -> list[str]:
    """Capture manifest identities before replacement; blobs are not manifest-delete candidates."""
    found: list[str] = []
    pending = [digest]
    while pending:
        current = pending.pop()
        if current in found:
            continue
        if not isinstance(current, str) or not DIGEST_RE.fullmatch(current):
            raise ToolError("replaced index has an invalid manifest digest")
        if len(found) >= MAX_REPLACED_MANIFESTS:
            raise ToolError("replaced manifest graph exceeds the capture limit")
        ref = f"{image}@{current}"
        if image_digest(ref) != current:
            raise ToolError("replaced manifest identity cannot be verified")
        body = read_index(ref)
        media_type = body.get("mediaType")
        if body.get("schemaVersion") != 2 or media_type not in INDEX_TYPES | MANIFEST_TYPES:
            raise ToolError("replaced manifest has an unsupported schema or media type")
        if not found and media_type not in INDEX_TYPES:
            raise ToolError("replaced release is not an index")
        found.append(current)
        if media_type in MANIFEST_TYPES:
            continue
        children = body.get("manifests")
        if not isinstance(children, list) or not children:
            raise ToolError("replaced index has no manifest descriptors")
        for child in reversed(children):
            if (
                not isinstance(child, dict)
                or child.get("mediaType") not in INDEX_TYPES | MANIFEST_TYPES
                or type(child.get("size")) is not int
                or child["size"] <= 0
                or not isinstance(child.get("digest"), str)
                or not DIGEST_RE.fullmatch(child["digest"])
            ):
                raise ToolError("replaced index has an invalid manifest descriptor")
            pending.append(child["digest"])
        if len(pending) > MAX_REPLACED_MANIFESTS:
            raise ToolError("replaced manifest descriptors exceed the capture limit")
    return found


def run_promote(args: argparse.Namespace) -> dict[str, str]:
    """Replace only recorded version state after all attestations succeeded; retries converge."""
    if not DIGEST_RE.match(args.digest):
        raise ToolError(f"'{args.digest}' is not a digest")
    if not re.fullmatch(rf"candidate-{re.escape(args.version)}-[0-9]+", args.candidate):
        raise ToolError("candidate tag does not identify the requested release")
    candidate_ref = f"{args.image}:{args.candidate}"
    if image_digest(candidate_ref) != args.digest:
        raise ToolError("candidate no longer resolves to the attested digest")
    state = read_index(f"{args.image}@{args.digest}").get("annotations", {})
    if state.get(f"{STATE_PREFIX}version") != args.version:
        raise ToolError("candidate release state does not match the requested version")
    previous = state.get(f"{STATE_PREFIX}previous-digest")
    previous_alias = state.get(f"{STATE_PREFIX}previous-latest")
    previous_version = state.get(f"{STATE_PREFIX}previous-version")
    replaced = state.get(f"{STATE_PREFIX}replaced-digests")
    if any(not isinstance(value, str) for value in (previous, previous_alias, previous_version, replaced)):
        raise ToolError("candidate lacks rollback, alias or replacement evidence")
    if any(value and not DIGEST_RE.fullmatch(value) for value in (previous, previous_alias, previous_version)):
        raise ToolError("candidate has invalid recorded identities")
    replaced_digests = replaced.split(",") if replaced else []
    if (
        len(replaced_digests) > MAX_REPLACED_MANIFESTS
        or any(not DIGEST_RE.fullmatch(value) for value in replaced_digests)
        or len(set(replaced_digests)) != len(replaced_digests)
        or (replaced_digests[0] if replaced_digests else "") != previous_version
    ):
        raise ToolError("candidate has invalid replacement graph evidence")
    if previous:
        require_rollback(args.image, previous)
    tags = registry_tags()
    ref = f"{args.image}:{args.version}"
    current = existing_digest(ref)
    if (current or "") not in (args.digest, previous_version):
        raise ToolError(f"{ref} has unexpected version state; refusing replacement")
    newest, reason = decide_latest(args.version, tags)
    alias = existing_digest(f"{args.image}:latest") or ""
    if newest and alias not in (args.digest, previous_alias):
        raise ToolError("latest has unexpected alias state; refusing promotion")
    intent_path = getattr(args, "cleanup_intent", None)
    if intent_path:
        Path(intent_path).write_text(
            json.dumps(
                {
                    "image": args.image,
                    "version": args.version,
                    "candidate": args.candidate,
                    "index_digest": args.digest,
                    "replaced_digests": replaced_digests,
                    "rollback_digest": previous,
                }
            )
            + "\n",
            encoding="utf-8",
        )
    if current != args.digest:
        if existing_digest(ref) != current or image_digest(candidate_ref) != args.digest:
            raise ToolError("candidate or version changed before replacement")
        push_tag(args.image, args.version, args.digest)
    if newest and alias != args.digest:
        newest, reason = decide_latest(args.version, registry_tags())
        if newest:
            if existing_digest(f"{args.image}:latest") not in (args.digest, previous_alias or None):
                raise ToolError("latest changed before alias promotion")
            if image_digest(candidate_ref) != args.digest or existing_digest(ref) != args.digest:
                raise ToolError("candidate or version changed before alias promotion")
            move_latest(args.image, args.digest)
    log("info", reason)
    return {
        "latest_published": str(newest).lower(),
        "rollback_reference": f"{args.image}@{previous}" if previous else "none",
    }


def push_tag(image: str, tag: str, digest: str) -> None:
    """Point a tag at the digest and read it back from the registry."""
    ref = f"{image}:{tag}"
    docker("buildx", "imagetools", "create", "--tag", ref, f"{image}@{digest}")
    if image_digest(ref) != digest:
        raise ToolError(f"{ref} does not resolve to {digest} after the push")
    log("info", f"Pushed {ref} -> {digest}")


def move_latest(image: str, digest: str) -> None:
    """Move latest to the digest; unlike a version tag it is meant to move."""
    push_tag(image, "latest", digest)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").strip().splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    image_id = sub.add_parser("image-id", help="Print the local image ID of REF.")
    image_id.add_argument("--ref", required=True)
    push = sub.add_parser("push", help="Push REF if it still names the scanned image; record the push digest.")
    push.add_argument("--ref", required=True)
    push.add_argument("--expect-id", required=True)
    push.add_argument("--out", required=True)
    assemble = sub.add_parser("assemble", help="Build and check the index (dry run).")
    assemble.add_argument("--image", required=True)
    assemble.add_argument("--digests-dir", required=True)
    assemble.add_argument("--work-dir", required=True)
    publish = sub.add_parser("publish", help="Publish and verify the run's candidate index.")
    publish.add_argument("--image", required=True)
    publish.add_argument("--work-dir", required=True)
    promote = sub.add_parser("promote", help="Promote the attested candidate from recorded pre-write identities.")
    promote.add_argument("--image", required=True)
    promote.add_argument("--version", required=True)
    promote.add_argument("--digest", required=True)
    promote.add_argument("--candidate", required=True)
    promote.add_argument("--cleanup-intent", help="Write attributable post-release cleanup evidence before promotion.")
    return parser


def main(argv: list[str] | None = None) -> int:
    print_header(SCRIPT, (__doc__ or "").strip().splitlines()[0], __author__, HELP_URL)
    args = build_parser().parse_args(argv)
    handlers = {
        "image-id": run_image_id,
        "push": run_push,
        "assemble": run_assemble,
        "publish": run_publish,
        "promote": run_promote,
    }
    try:
        if platform.system() != "Linux":
            raise ToolError("this script needs a Linux runner with docker")
        image = getattr(args, "image", None)
        if image is not None and not REPO_RE.match(image):
            raise ToolError(f"'{image}' is not a Docker Hub repository name")
        version = getattr(args, "version", None)
        if version and not VERSION_RE.match(version):
            raise ToolError(f"'{version}' is not a release version")
        write_outputs(handlers[args.command](args))
    except (ToolError, PruneError, OSError, ValueError, KeyError) as exc:
        log("error", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
