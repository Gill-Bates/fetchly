#!/usr/bin/env python3
"""Order fetchly's Docker Hub tags: decide whether ``latest`` may move and prune older releases.

Modes: ``decide-latest`` prints ``publish_latest=true|false`` from a fresh tag listing;
``prune`` deletes older releases. Both read VERSION, DOCKERHUB_USERNAME and DOCKERHUB_TOKEN.
"""

import http.client
import json
import os
import re
import sys
import time
import urllib.parse

HUB = "https://hub.docker.com/v2"
REPOSITORY = "fetchly"
LATEST = "latest"
ARCH_SUFFIXES = {
    "amd64", "arm64", "arm", "armv6", "armv7", "386",
    "ppc64le", "s390x", "riscv64", "mips64le", "loong64",
}  # fmt: skip
STABLE = (1, ())
VERSION_RE = re.compile(r"^(\d+\.\d+(?:\.\d+)*)(?:-([0-9A-Za-z.-]+))?$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
TAG_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")


class PruneError(Exception):
    """Docker Hub answered unexpectedly; nothing further may be deleted."""


def say(message, stream=None):
    (stream or sys.stdout).write(f"{message}\n")


def suffix_key(suffix):
    # Numeric identifiers compare as numbers, so rc.10 sorts above rc.2.
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in suffix.split("."))


def key(tag):
    """Sort key of a release tag, or None for anything that is not a release."""
    match = VERSION_RE.match(tag)
    if not match:
        return None
    suffix = match.group(2)
    if suffix in ARCH_SUFFIXES:
        return None
    # 1.6 and 1.6.0 are one release: fetchly has published both shapes.
    release = tuple(int(part) for part in match.group(1).split("."))
    release += (0,) * (3 - len(release))
    # A prerelease sorts below its own release, which `sort -V` gets backwards.
    return (release, (0, suffix_key(suffix)) if suffix else STABLE)


def newer_than(version, tags):
    current = key(version)
    if current is None:
        raise PruneError(f"unparseable version: {version!r}")
    return sorted(tag for tag in tags if (other := key(tag)) is not None and other > current)


def newer_stable_than(version, tags):
    """Stable releases above ``version``; ``latest`` is the highest published stable release."""
    current = key(version)
    if current is None:
        raise PruneError(f"unparseable version: {version!r}")
    return sorted(tag for tag in tags if (other := key(tag)) is not None and other[1] == STABLE and other > current)


def decide_latest(version, tags):
    """Return ``(publish, reason)``: only the highest stable release may move ``latest``."""
    if "-" in version:
        return False, f"{version} is a prerelease"
    newer = newer_stable_than(version, tags)
    if newer:
        return (
            False,
            f"newer stable releases are published ({', '.join(newer)}), and 'latest' must never move backwards",
        )
    return True, f"{version} is the newest published stable release"


def select_deletions(version, tags):
    """Return the tags to delete from a complete ``{name: digest}`` listing.

    Raises:
        PruneError: ``version`` and ``latest`` are not both published as one image.
    """
    # A prerelease does not move 'latest', so the stable release behind it must stay.
    if "-" in version or newer_than(version, tags):
        return []
    digest = tags.get(version)
    if not digest or not DIGEST_RE.match(digest) or tags.get(LATEST) != digest:
        raise PruneError(f"'{version}' and '{LATEST}' are not published as the same image")

    current = key(version)
    doomed = []
    for tag in sorted(tags):
        base, _, arch = tag.rpartition("-")
        other = key(base if arch in ARCH_SUFFIXES else tag)
        if other is not None and other < current:
            doomed.append(tag)
    return doomed


def request(method, url, token=None, payload=None):
    """Return ``(status, body)`` for a Docker Hub URL; transport failures raise PruneError."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if payload is None else json.dumps(payload).encode()
    parts = urllib.parse.urlsplit(url)
    connection = http.client.HTTPSConnection(parts.netloc, timeout=30)
    try:
        connection.request(method, f"{parts.path}?{parts.query}" if parts.query else parts.path, data, headers)
        response = connection.getresponse()
        return response.status, response.read()
    except (OSError, http.client.HTTPException) as error:
        raise PruneError(f"{method} {url} failed: {error}") from error
    finally:
        connection.close()


def parse_object(body, what):
    try:
        value = json.loads(body)
    except ValueError as error:
        raise PruneError(f"{what} is not JSON") from error
    if not isinstance(value, dict):
        raise PruneError(f"{what} is not a JSON object")
    return value


def list_tags(base, token):
    """Return every published tag with its digest; a partial listing raises."""
    tags = {}
    url = f"{base}?page_size=100"
    seen = set()
    while url:
        # The bearer token must not follow a foreign 'next' link, and a loop must end.
        if not url.startswith(f"{HUB}/") or url in seen:
            raise PruneError("unexpected pagination link in the tag listing")
        seen.add(url)
        status, body = request("GET", url, token)
        if status != 200:
            raise PruneError(f"tag listing returned HTTP {status}")
        page = parse_object(body, "tag listing")
        results = page.get("results")
        if not isinstance(results, list) or "next" not in page:
            raise PruneError("tag listing lacks 'results' or 'next'")
        for entry in results:
            name = entry.get("name") if isinstance(entry, dict) else None
            if not isinstance(name, str) or not TAG_RE.match(name):
                raise PruneError("tag listing holds an entry without a valid name")
            tags[name] = entry.get("digest")
        url = page["next"]
        if url is not None and not isinstance(url, str):
            raise PruneError("unexpected pagination link in the tag listing")
    return tags


def wait_until_absent(url, token):
    for _ in range(12):
        status, _body = request("GET", url, token)
        if status == 404:
            return
        if status != 200:
            raise PruneError(f"could not verify a deletion: HTTP {status}")
        time.sleep(5)
    raise PruneError(f"tag still visible after deletion: {url}")


def login(namespace, password):
    status, body = request("POST", f"{HUB}/users/login/", payload={"username": namespace, "password": password})
    if status != 200:
        raise PruneError(f"Docker Hub login returned HTTP {status}")
    answer = parse_object(body, "login response")
    token = answer.get("token") or answer.get("access_token")
    if not isinstance(token, str) or not token:
        raise PruneError("Docker Hub login returned no token")
    say(f"::add-mask::{token}", sys.stderr)
    return token


def fresh_tags(namespace, password):
    """Log in and return ``(tags_url, {tag: digest})`` as published right now."""
    token = login(namespace, password)
    base = f"{HUB}/namespaces/{urllib.parse.quote(namespace)}/repositories/{REPOSITORY}/tags"
    return base, token, list_tags(base, token)


def prune(version, namespace, password):
    base, token, tags = fresh_tags(namespace, password)
    if newer := newer_than(version, tags):
        say(f"Newer releases are published ({', '.join(newer)}); nothing is deleted.")
        return
    if "-" in version:
        say(f"{version} is a prerelease; nothing is deleted.")
        return

    doomed = select_deletions(version, tags)
    for tag in doomed:
        url = f"{base}/{tag}"
        status, _body = request("DELETE", url, token)
        if status == 404:
            say(f"Already absent: {tag}")
        elif status in (202, 204):
            wait_until_absent(url, token)
            say(f"Deleted: {tag}")
        else:
            raise PruneError(f"deleting '{tag}' returned HTTP {status} (does the token have Delete permission?)")

    for tag in sorted(set(tags) - set(doomed)):
        say(f"Kept: {tag}")


def main(argv):
    try:
        if argv == ["decide-latest"]:
            version = os.environ["VERSION"]
            _base, _token, tags = fresh_tags(os.environ["DOCKERHUB_USERNAME"], os.environ["DOCKERHUB_TOKEN"])
            publish, reason = decide_latest(version, tags)
            say(f"{'Moving' if publish else 'Skipping'} 'latest': {reason}.", sys.stderr)
            say(f"publish_latest={str(publish).lower()}")
        elif argv == ["prune"]:
            prune(os.environ["VERSION"], os.environ["DOCKERHUB_USERNAME"], os.environ["DOCKERHUB_TOKEN"])
        else:
            say("usage: release_tags.py decide-latest|prune", sys.stderr)
            return 2
    except PruneError as error:
        say(f"ERROR: {error}", sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
