#!/usr/bin/env python3
"""Require identical component versions for every published architecture."""

import os
from pathlib import Path

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def read_versions(path: Path) -> dict[str, str]:
    result = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        name, _, value = line.partition("=")
        result[name] = value
    return result


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    root = Path(os.environ["RUNNER_TEMP"])
    files = sorted((root / "toolchain").glob("*.txt"))
    if not files:
        log("error", "No toolchain manifests were published by the build jobs")
        return 1
    recorded = {path.stem: read_versions(path) for path in files}
    for arch, versions in recorded.items():
        log("info", f"--- {arch} ---")
        for name, value in sorted(versions.items()):
            log("info", f"  {name}={value}")
    digests = {path.name for path in (root / "digests").iterdir()}
    if set(recorded) != digests or len(recorded) < 2:
        log(
            "error",
            f"Toolchain manifests {sorted(recorded)} and image digests {sorted(digests)} "
            "must cover the same, at least two, architectures",
        )
        return 1
    names = sorted({name for versions in recorded.values() for name in versions})
    mismatches = []
    for name in names:
        seen = {arch: versions.get(name, "<missing>") for arch, versions in recorded.items()}
        if len(set(seen.values())) > 1:
            detail = ", ".join(f"{arch}={value}" for arch, value in sorted(seen.items()))
            mismatches.append(f"{name}: {detail}")
    if mismatches:
        log("error", "The architectures do not carry the same versions:")
        for mismatch in mismatches:
            log("error", mismatch)
        log(
            "error",
            "Every rolling component is resolved once in the meta job and passed to both builds, "
            "so this means a build arg did not reach the Dockerfile, or a stale cached layer was reused.",
        )
        return 1
    log("info", f"{', '.join(sorted(recorded))} carry identical versions of all {len(names)} components")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
