#!/usr/bin/env python3
"""Delete only declared architecture fragment tags, never release history or digests."""

import os
import urllib.parse
from pathlib import Path

from ci_output import REPO_URL, log, print_header
from release_tags import HUB, TAG_RE, PruneError, login, request
from release_version import VERSION_RE

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def clean_fragments() -> int:
    if os.environ["INTENT_DOWNLOAD_OUTCOME"] == "failure":
        raise PruneError("Fragment tag intents could not be downloaded; fragment tags may remain on Docker Hub")
    version = os.environ.get("VERSION", "")
    if not version:
        log("info", "No version resolved - nothing was pushed, nothing to clean up.")
        return 0
    files = sorted((Path(os.environ["RUNNER_TEMP"]) / "intents").glob("*"))
    if not files:
        log("info", "No fragment tag was declared - nothing was pushed.")
        return 0
    if VERSION_RE.fullmatch(version) is None:
        raise PruneError("VERSION must be an admitted release version")
    namespace = os.environ["DOCKERHUB_USERNAME"]
    repository = os.environ["REPOSITORY"]
    if not namespace or not TAG_RE.fullmatch(namespace) or repository != "fetchly":
        raise PruneError("Fragment cleanup requires a valid Docker Hub namespace and fetchly repository")
    tags = [f"{version}-{path.name}" for path in files]
    if any(not path.is_file() or not TAG_RE.fullmatch(tag) for path, tag in zip(files, tags, strict=True)):
        raise PruneError("Fragment intents must be regular files naming valid fragment tags")
    token = login(namespace, os.environ["DOCKERHUB_TOKEN"])
    base = f"{HUB}/namespaces/{urllib.parse.quote(namespace)}/repositories/{repository}/tags"
    for tag in tags:
        status, _body = request("DELETE", f"{base}/{urllib.parse.quote(tag)}", token)
        if status in (202, 204):
            log("info", f"Deleted fragment tag: {tag}")
        elif status == 404:
            log("info", f"Fragment tag already absent: {tag}")
        else:
            raise PruneError(f"Failed to delete '{tag}' (HTTP {status})")
    return 0


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    try:
        return clean_fragments()
    except (KeyError, OSError, PruneError) as exc:
        log("error", str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
