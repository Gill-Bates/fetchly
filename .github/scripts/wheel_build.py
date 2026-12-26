#!/usr/bin/env python3
"""Build the validated private wheel variant without passing credentials as build arguments."""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path

from ci_output import REPO_URL, log, print_header
from wheel_matrix import VARIANTS

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def command(target: str, output: Path, source: Path) -> list[str]:
    if target not in {variant["platform"] for variant in VARIANTS.values()}:
        raise ValueError("Wheel build platform is not a supported variant")
    if output == source or source in output.parents:
        raise ValueError("Wheel build output must stay outside the checkout")
    return [
        "docker",
        "buildx",
        "build",
        "--pull",
        "--secret",
        "id=python_libraries_token,env=RELEASE_TOKEN",
        "--platform",
        target,
        "--target",
        "export",
        "--provenance=false",
        "--output",
        f"type=local,dest={output}",
        "-f",
        "docker/Dockerfile.wheels",
        ".",
    ]


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    try:
        if platform.system() != "Linux":
            raise ValueError("The wheel builder requires a Linux runner")
        if not os.environ.get("RELEASE_TOKEN"):
            raise ValueError("Missing RELEASE_TOKEN; unavailable to fork pull requests")
        output = Path(os.environ["ARTIFACT_DIR"]).resolve()
        return subprocess.run(command(os.environ["PLATFORM"], output, Path.cwd().resolve()), check=False).returncode
    except (ValueError, KeyError, OSError) as exc:
        log("error", str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
