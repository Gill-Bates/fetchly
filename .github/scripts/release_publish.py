#!/usr/bin/env python3
#
# .github/scripts/release_publish.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Assemble, verify and publish the multi-arch release index on Docker Hub.
`image-id` records the local image ID, `push` pushes that image and records the digest
the push reports, `assemble` builds and checks the index from
digests, `publish` writes it to the version tag (a rebuild replaces the previous index)
and reads it back, and `latest` moves latest from the verified digest when the release
workflow found the version to be the newest; `resolve` reads a published version back
into its index and per-platform digests.
"""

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

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
REPO_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+(\.[0-9]+)?(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$")
ARCH_RE = re.compile(r"^[a-z0-9]+$")
DOCKER_TIMEOUT_SECONDS = 300
PUSH_TIMEOUT_SECONDS = 1800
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


def child_digests(index: dict[str, Any]) -> list[dict[str, str]]:
    """Return arch, platform and digest of every real platform child of an index."""
    children = []
    for arch, name, manifest in _platform_manifests(index):
        digest = str(manifest.get("digest", ""))
        if not DIGEST_RE.match(digest):
            raise ToolError(f"child {name} has no valid digest")
        children.append({"arch": arch, "platform": name, "digest": digest})
    return children


def run_resolve(args: argparse.Namespace) -> dict[str, str]:
    """Resolve a published version; its platforms must equal the expected list."""
    ref = f"{args.image}:{args.version}"
    digest = image_digest(ref)
    index = read_index(f"{args.image}@{digest}")
    expected = sorted(args.platforms.split())
    actual = platforms_of(index)
    if not expected or expected != actual:
        raise ToolError(f"{ref} describes {actual or 'no platform'}, expected {expected}")
    children = child_digests(index)
    log("info", f"{ref} -> {digest}")
    for child in children:
        log("info", f"  {child['platform']} -> {child['digest']}")
    matrix = [{"arch": c["arch"], "digest": c["digest"]} for c in children]
    return {
        "version": args.version,
        "index_digest": digest,
        "matrix": json.dumps({"include": matrix}, separators=(",", ":")),
    }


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
    """Write the verified index to the version tag; an existing tag is replaced."""
    version = os.environ.get("VERSION", "")
    if not VERSION_RE.match(version):
        raise ToolError(f"VERSION '{version}' is not a release version")
    entries = matrix_entries(os.environ.get("MATRIX", ""))
    work = Path(args.work_dir)
    sources = work.joinpath("sources.txt").read_text(encoding="utf-8").split()
    verified = json.loads(work.joinpath("index.json").read_text(encoding="utf-8"))
    ref = f"{args.image}:{version}"
    previous = existing_digest(ref)
    docker("buildx", "imagetools", "create", "--tag", ref, *sources)
    # The registry's copy is what gets verified, not this job's own output.
    published = read_index(ref)
    if published != verified:
        raise ToolError(f"{ref} differs from the verified index")
    require_platforms(published, entries)
    digest = image_digest(ref)
    if previous is not None and previous != digest:
        log("info", f"Replaced {ref}: {previous} -> {digest}")
    else:
        log("info", f"Published {ref} -> {digest}")
    return {"index_digest": digest}


def run_latest(args: argparse.Namespace) -> dict[str, str]:
    """Move latest to the verified index when the release workflow found VERSION the newest."""
    if not DIGEST_RE.match(args.digest):
        raise ToolError(f"'{args.digest}' is not a digest")
    ref = f"{args.image}:{args.version}"
    # Read again: the publish job's output is a hint until the registry confirms it.
    if image_digest(ref) != args.digest:
        raise ToolError(f"{ref} no longer resolves to {args.digest}")
    if args.is_newest != "true":
        log("info", f"Skipping 'latest' for {args.version}: a newer version is already published")
        return {"latest_published": "false"}
    move_latest(args.image, args.digest)
    return {"latest_published": "true"}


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
    publish = sub.add_parser("publish", help="Write the verified index to the version tag (replacing it).")
    publish.add_argument("--image", required=True)
    publish.add_argument("--work-dir", required=True)
    latest = sub.add_parser("latest", help="Move latest when VERSION is the newest published release.")
    latest.add_argument("--image", required=True)
    latest.add_argument("--version", required=True)
    latest.add_argument("--digest", required=True)
    latest.add_argument("--is-newest", required=True, choices=("true", "false"))
    resolve = sub.add_parser("resolve", help="Resolve a published version to its platform digests.")
    resolve.add_argument("--image", required=True)
    resolve.add_argument("--version", required=True)
    resolve.add_argument("--platforms", required=True, help="Space-separated os/arch list to expect")
    return parser


def main(argv: list[str] | None = None) -> int:
    print_header(SCRIPT, (__doc__ or "").strip().splitlines()[0], __author__, HELP_URL)
    args = build_parser().parse_args(argv)
    handlers = {
        "image-id": run_image_id,
        "push": run_push,
        "assemble": run_assemble,
        "publish": run_publish,
        "latest": run_latest,
        "resolve": run_resolve,
    }
    try:
        if platform.system() != "Linux":
            raise ToolError("this script needs a Linux runner with docker")
        image = getattr(args, "image", None)
        if image is not None and not REPO_RE.match(image):
            raise ToolError(f"'{image}' is not a Docker Hub repository name")
        version = getattr(args, "version", None)
        # Only resolve reads a moving tag; everything that writes needs a release version.
        if version and not (VERSION_RE.match(version) or (args.command == "resolve" and version == "latest")):
            raise ToolError(f"'{version}' is not a release version")
        write_outputs(handlers[args.command](args))
    except (ToolError, OSError, ValueError) as exc:
        log("error", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
