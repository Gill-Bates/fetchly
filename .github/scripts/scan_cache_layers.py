#!/usr/bin/env python3
#
# .github/scripts/scan_cache_layers.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#
"""Scan the public registry build cache for private source leftovers.

The cache is exported with mode=max, so every stage layer is readable by anyone.
Each layer's file list is checked for source or build artefacts of the private
gillbates-* packages. Usage: scan_cache_layers.py IMAGE TAG (env DOCKERHUB_USERNAME, DOCKERHUB_TOKEN).
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import sys
import tarfile
import urllib.parse

MANIFEST_TYPES = "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
PRIVATE_PATH = re.compile(r"gillbates", re.IGNORECASE)
SOURCE_SUFFIXES = (".pyc", ".pyx", ".pxd", ".pyi", ".c", ".cc", ".cpp", ".h", ".hpp")
ANYWHERE = re.compile(r"python-libraries|(^|/)\.git(/|$)|(^|/)pip-(wheel|req-build|install)-")


def forbidden(path: str) -> str | None:
    """Return why a layer path must not be public, or None."""
    if ANYWHERE.search(path):
        return "private repository checkout or pip build directory"
    if not PRIVATE_PATH.search(path):
        return None
    name = path.rsplit("/", 1)[-1]
    if "__pycache__" in path or name.endswith(SOURCE_SUFFIXES):
        return "source or bytecode of a private package"
    if name.endswith(".py") and name != "__init__.py":
        return "Python implementation of a private package"
    return None


def say(message: str, stream=None) -> None:
    (stream or sys.stdout).write(f"{message}\n")


class RegistryError(Exception):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status


def get(host: str, path: str, headers: dict[str, str], redirects: int = 3) -> http.client.HTTPResponse:
    """GET over TLS; a redirect is followed without the registry credentials (blobs sit on a CDN)."""
    connection = http.client.HTTPSConnection(host, timeout=120)
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    if response.status in (301, 302, 303, 307, 308) and redirects:
        target = urllib.parse.urlsplit(response.getheader("Location", ""))
        if target.scheme != "https" or not target.hostname:
            raise RegistryError(response.status, f"{host}{path}")
        response.close()
        location = f"{target.path}?{target.query}" if target.query else target.path or "/"
        host = f"{target.hostname}:{target.port}" if target.port else target.hostname
        return get(host, location, {}, redirects - 1)
    if response.status != 200:
        raise RegistryError(response.status, f"{host}{path}")
    return response


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        say("usage: scan_cache_layers.py IMAGE TAG", sys.stderr)
        return 2
    image, tag = argv[1], argv[2]
    basic = base64.b64encode(f"{os.environ['DOCKERHUB_USERNAME']}:{os.environ['DOCKERHUB_TOKEN']}".encode()).decode()
    scope = urllib.parse.quote(f"repository:{image}:pull")
    with get(
        "auth.docker.io",
        f"/token?service=registry.docker.io&scope={scope}",
        {"Authorization": f"Basic {basic}"},
    ) as response:
        token = json.load(response)["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    try:
        with get(
            "registry-1.docker.io", f"/v2/{image}/manifests/{tag}", bearer | {"Accept": MANIFEST_TYPES}
        ) as response:
            manifest = json.load(response)
    except RegistryError as exc:
        if exc.status == 404:
            say(f"✓ no registry cache {tag} published, nothing to scan")
            return 0
        raise
    layers = manifest.get("layers", [])
    if not layers:
        say(f"✗ cache manifest {tag} lists no layers - cannot confirm it is clean", sys.stderr)
        return 1
    problems = 0
    for layer in layers:
        digest = layer["digest"]
        with (
            get("registry-1.docker.io", f"/v2/{image}/blobs/{digest}", bearer) as blob,
            tarfile.open(fileobj=blob, mode="r|*") as archive,
        ):
            for member in archive:
                reason = forbidden(member.name)
                if reason:
                    say(f"✗ {digest[:19]}: {member.name}: {reason}", sys.stderr)
                    problems += 1
    if problems:
        return 1
    say(f"✓ {len(layers)} cache layer(s) of {tag} hold no private sources or build leftovers")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
