#!/usr/bin/env python3
"""Validate requested wheel architectures and emit only fixed supported build variants."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from ci_output import REPO_URL, log, print_header, write_outputs

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"
VARIANTS = {
    "amd64": {"arch": "amd64", "runner": "ubuntu-26.04", "platform": "linux/amd64"},
    "arm64": {"arch": "arm64", "runner": "ubuntu-26.04-arm", "platform": "linux/arm64"},
}


def matrix(raw: str) -> dict[str, list[dict[str, str]]]:
    requested = json.loads(raw)
    if not isinstance(requested, list) or not requested or len(requested) > len(VARIANTS):
        raise ValueError("Wheel platforms must be a non-empty list of supported architectures")
    selected: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in requested:
        if not isinstance(row, dict) or not isinstance(row.get("arch"), str) or row["arch"] not in VARIANTS:
            raise ValueError("Unknown wheel architecture; supported: amd64, arm64")
        variant = VARIANTS[row["arch"]]
        if row["arch"] in seen:
            raise ValueError("Duplicate wheel architecture")
        if any(key in row and row[key] != variant[key] for key in ("runner", "platform")):
            raise ValueError("Wheel runner or platform does not match its supported architecture")
        seen.add(row["arch"])
        selected.append(dict(variant))
    return {"include": selected}


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    try:
        write_outputs({"matrix": json.dumps(matrix(os.environ.get("WHEEL_PLATFORMS", "")), separators=(",", ":"))})
    except (ValueError, OSError) as exc:
        log("error", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
