#!/usr/bin/env python3
"""Install only the verified current-run CI toolkit, or check the runtime private package set."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tomllib
from pathlib import Path

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[2]
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def verified_paths(artifact: Path) -> list[Path]:
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/private_wheels.py"),
            "--lock",
            str(ROOT / "uv.lock"),
            "verify",
            str(artifact),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return [Path(line) for line in result.stdout.splitlines()]


def install(artifact: Path) -> None:
    paths = verified_paths(artifact)
    selected = [path for path in paths if path.name.startswith("gillbates_ci_toolkit-")]
    if len(selected) != 1:
        raise ValueError("Verified artifact must contain exactly one CI toolkit wheel")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--no-compile",
            "--no-cache-dir",
            "--only-binary",
            ":all:",
            str(selected[0]),
        ],
        check=True,
        timeout=120,
    )
    subprocess.run([sys.executable, str(SCRIPT.parent / "ci-toolkit.py")], check=True, timeout=30)


def runtime_check(artifact: Path, image_id: str) -> None:
    verified_paths(artifact)
    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    names = {item.split(" @ ", 1)[0] for item in manifest["project"]["dependencies"] if item.startswith("gillbates-")}
    locked = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))["package"]
    expected = Path(os.environ["RUNNER_TEMP"]) / "expected-runtime-private.txt"
    expected.write_text(
        "".join(f"{item['name']}=={item['version']}\n" for item in locked if item["name"] in names), encoding="utf-8"
    )
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "python",
            "-v",
            f"{artifact / 'checker'}:/check:ro",
            "-v",
            f"{expected}:/expected.txt:ro",
            image_id,
            "/check/check_private_packages.py",
            "tree",
            "/venv/lib/python3.14/site-packages",
            "--expected",
            "/expected.txt",
            "--local-wheel-prefix",
            "file:///tmp/libs-wheels/",
        ],
        check=True,
        timeout=120,
    )
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "python",
            "-v",
            f"{ROOT / 'docker/check_private_imports.py'}:/check/check_private_imports.py:ro",
            "-v",
            f"{ROOT / 'tools/private_wheels.py'}:/check/tools/private_wheels.py:ro",
            image_id,
            "/check/check_private_imports.py",
            "/venv/lib/python3.14/site-packages",
        ],
        check=True,
        timeout=120,
    )


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("install", "runtime-check"), nargs="?", default="install")
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--image-id")
    args = parser.parse_args()
    try:
        if args.command == "install":
            install(args.artifact)
        else:
            if not args.image_id:
                raise ValueError("Runtime check requires the checked image ID")
            runtime_check(args.artifact, args.image_id)
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        log("error", f"CI toolkit consumer failed: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
