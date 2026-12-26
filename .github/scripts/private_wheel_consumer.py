#!/usr/bin/env python3
"""Print provenance before invoking the immutable shared private-wheel verifier."""

import subprocess
import sys
from pathlib import Path

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def main(argv: list[str] | None = None) -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    producer = SCRIPT.parents[2] / "tools/private_wheels.py"
    try:
        return subprocess.run(
            [sys.executable, str(producer), *(sys.argv[1:] if argv is None else argv)], check=False
        ).returncode
    except OSError as exc:
        log("error", f"Shared wheel verifier could not start ({exc.__class__.__name__})")
        return 1


if __name__ == "__main__":
    sys.exit(main())
