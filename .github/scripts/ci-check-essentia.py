#!/usr/bin/env python3
"""Check the verifier syntax and reject repository-pinned Essentia revisions."""

import ast
import re
import sys
from pathlib import Path

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def check(root: Path) -> None:
    ast.parse((root / "docker/essentia_check.py").read_text(encoding="utf-8"))
    if (root / "docker/essentia.ref").exists():
        raise ValueError("Essentia must not be pinned in docker/essentia.ref")
    for name in ("docker/build-essentia.sh", "docker/Dockerfile", "tools/docker-build.sh"):
        text = (root / name).read_text(encoding="utf-8")
        if re.search(r"ESSENTIA_REF=[\"']?[0-9a-f]{40}", text):
            raise ValueError(f"Essentia must not be pinned in {name}")


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    try:
        check(Path.cwd())
    except (OSError, ValueError, SyntaxError) as exc:
        log("error", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
