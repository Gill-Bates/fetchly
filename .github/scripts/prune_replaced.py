#!/usr/bin/env python3
#
# .github/scripts/prune_replaced.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#
"""Delete the Docker Hub objects a release run replaced.

Re-pointing a tag (a rebuilt version, latest, a build cache, an arch tag) leaves the previous
image or index behind as an untagged object. ``snapshot`` records every digest the tags reach
before the run; ``prune`` deletes those that no tag reaches any more. A digest still reachable
from any tag is never deleted. Usage: prune_replaced.py snapshot|prune FILE
(env IMAGE_NAME, DOCKERHUB_USERNAME, DOCKERHUB_TOKEN).
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
ACCEPT = (
    "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
)
HOST = "registry-1.docker.io"


def say(message: str, stream=None) -> None:
    (stream or sys.stdout).write(f"{message}\n")


class Registry:
    """The three registry calls the pruning needs; tests replace this class with a fake."""

    def __init__(self, image: str, token: str):
        self.image = image
        self.token = token

    def _request(self, method: str, path: str, headers: dict[str, str] | None = None):
        connection = http.client.HTTPSConnection(HOST, timeout=30)
        try:
            connection.request(
                method,
                f"/v2/{self.image}/{path}",
                headers={"Authorization": f"Bearer {self.token}", **(headers or {})},
            )
            response = connection.getresponse()
            body = response.read()
            return response.status, response.getheader("Docker-Content-Digest", ""), body
        except http.client.HTTPException as error:
            raise RuntimeError(f"{method} {path} failed: {error}") from error
        finally:
            connection.close()

    def list_tags(self) -> list[str]:
        tags: list[str] = []
        last = ""
        while True:
            suffix = f"&last={urllib.parse.quote(last)}" if last else ""
            status, _, body = self._request("GET", f"tags/list?n=100{suffix}")
            if status == 404:
                return tags
            if status != 200:
                raise RuntimeError(f"listing tags failed: HTTP {status}")
            page = json.loads(body).get("tags") or []
            if not page:
                return tags
            tags += page
            last = page[-1]

    def manifest(self, reference: str) -> tuple[int, str, dict | None]:
        status, digest, body = self._request("GET", f"manifests/{urllib.parse.quote(reference)}", {"Accept": ACCEPT})
        return status, digest, json.loads(body) if status == 200 else None

    def delete(self, digest: str) -> int:
        return self._request("DELETE", f"manifests/{digest}")[0]


def reachable(registry) -> list[str]:
    """Every digest a tag reaches, parents before their children, without duplicates."""
    found: dict[str, None] = {}
    for tag in registry.list_tags():
        status, digest, body = registry.manifest(tag)
        if status == 404:
            continue
        if status != 200 or not DIGEST_RE.fullmatch(digest):
            raise RuntimeError(f"cannot read tag {tag}: HTTP {status}")
        found[digest] = None
        for child in (body or {}).get("manifests", []):
            found[child["digest"]] = None
    return list(found)


def prune(registry, before: list[str]) -> tuple[list[str], list[str]]:
    """Delete the digests of ``before`` that no tag reaches now; returns (deleted, kept)."""
    invalid = [d for d in before if not DIGEST_RE.fullmatch(d)]
    if invalid:
        raise ValueError(f"invalid digest(s): {', '.join(invalid)}")
    current = set(reachable(registry))
    deleted: list[str] = []
    kept: list[str] = []
    for digest in before:
        if digest in current:
            kept.append(digest)
            continue
        status = registry.delete(digest)
        if status not in (202, 404):
            raise RuntimeError(f"deleting {digest} failed with HTTP {status}; the step is safe to re-run")
        say(f"{'Deleted' if status == 202 else 'Already gone:'} {digest}")
        deleted.append(digest)
    return deleted, kept


def login(image: str) -> Registry:
    basic = base64.b64encode(f"{os.environ['DOCKERHUB_USERNAME']}:{os.environ['DOCKERHUB_TOKEN']}".encode()).decode()
    scope = urllib.parse.quote(f"repository:{image}:pull,delete")
    connection = http.client.HTTPSConnection("auth.docker.io", timeout=30)
    try:
        connection.request(
            "GET", f"/token?service=registry.docker.io&scope={scope}", headers={"Authorization": f"Basic {basic}"}
        )
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"registry token request failed: HTTP {response.status}")
        answer = json.loads(response.read())
    except http.client.HTTPException as error:
        raise RuntimeError(f"registry token request failed: {error}") from error
    finally:
        connection.close()
    token = answer.get("token") if isinstance(answer, dict) else None
    if not isinstance(token, str) or not token:
        raise RuntimeError("registry token response holds no token")
    return Registry(image, token)


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in {"snapshot", "prune"}:
        say("usage: prune_replaced.py snapshot|prune FILE", sys.stderr)
        return 2
    try:
        registry = login(os.environ["IMAGE_NAME"])
        if argv[1] == "snapshot":
            digests = reachable(registry)
            Path(argv[2]).write_text(json.dumps(digests), encoding="utf-8")
            say(f"Recorded {len(digests)} digest(s) reachable from tags.")
            return 0
        before = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
        deleted, kept = prune(registry, before)
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        say(f"ERROR: {error}", sys.stderr)
        return 1
    say(f"Replaced objects: {len(deleted)} deleted, {len(kept)} still referenced and kept.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
