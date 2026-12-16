#!/usr/bin/env python3
"""Check a pushed multi-arch index against the digests the build jobs published.

Usage: verify_manifest.py MANIFEST_JSON EXPECTED_FILE
EXPECTED_FILE holds one ``os/arch sha256:<digest>`` line per platform. On success the
sha256 of the raw index is printed as ``index_digest=sha256:...`` for the caller.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


class VerifyError(Exception):
    """The index does not describe exactly the images that were built."""


def read_expected(text):
    """Parse the expected platform-to-digest map; malformed or repeated lines raise."""
    expected = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split()
        if len(fields) != 2 or not DIGEST_RE.match(fields[1]):
            raise VerifyError(f"malformed expected entry: {line!r}")
        if fields[0] in expected:
            raise VerifyError(f"expected platform listed twice: {fields[0]}")
        expected[fields[0]] = fields[1]
    if not expected:
        raise VerifyError("no expected platforms were given")
    if len(set(expected.values())) != len(expected):
        raise VerifyError("the build jobs published the same digest for several platforms")
    return expected


def index_platforms(raw):
    """Return ``{platform: [digest, ...]}`` for the real image entries of an index."""
    try:
        index = json.loads(raw)
    except ValueError as error:
        raise VerifyError("manifest is not JSON") from error
    manifests = index.get("manifests") if isinstance(index, dict) else None
    if not isinstance(manifests, list):
        raise VerifyError("manifest is not an index")

    found = {}
    for entry in manifests:
        platform = entry.get("platform") or {}
        architecture = platform.get("architecture")
        # Attestations ride along as unknown/unknown entries.
        if not architecture or architecture == "unknown":
            continue
        # The variant stays part of the identity, so linux/arm/v6 and v7 are two entries.
        name = "/".join(part for part in (platform.get("os"), architecture, platform.get("variant")) if part)
        found.setdefault(name, []).append(entry.get("digest"))
    return found


def verify(raw, expected):
    """Raise unless every expected platform appears once, with exactly its expected digest."""
    found = index_platforms(raw)
    problems = [f"unexpected platform {name}" for name in sorted(found.keys() - expected.keys())]
    problems += [f"missing platform {name}" for name in sorted(expected.keys() - found.keys())]
    for name in sorted(found.keys() & expected.keys()):
        digests = found[name]
        if len(digests) > 1:
            problems.append(f"duplicate platform {name}")
        elif digests[0] != expected[name]:
            problems.append(f"{name} has digest {digests[0]}, expected {expected[name]}")
    if problems:
        raise VerifyError("; ".join(problems))
    return sorted(found)


def main(argv):
    if len(argv) != 2:
        sys.stderr.write("usage: verify_manifest.py MANIFEST_JSON EXPECTED_FILE\n")
        return 2
    try:
        raw = Path(argv[0]).read_bytes()
        expected = read_expected(Path(argv[1]).read_text(encoding="utf-8"))
        platforms = verify(raw, expected)
    except (OSError, VerifyError) as error:
        sys.stderr.write(f"FAIL: {error}\n")
        return 1
    sys.stderr.write(f"OK: {argv[0]} describes {', '.join(platforms)}\n")
    sys.stdout.write(f"index_digest=sha256:{hashlib.sha256(raw).hexdigest()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
