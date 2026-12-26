#!/usr/bin/env python3
"""Scan the complete Python lock, including development dependencies, without installing packages."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def scan(lock: Path, output: Path) -> int:
    lock = lock.resolve()
    output = output.resolve()
    if not lock.is_file() or not lock.stat().st_size:
        raise ValueError("Dependency scan requires a non-empty uv.lock")
    if output == lock.parent or lock.parent in output.parents:
        raise ValueError("Dependency scan evidence must stay outside the checkout")
    target = output / "input"
    target.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(lock, target / "uv.lock")
    (output / "empty.ignore").write_text("", encoding="utf-8")
    command = [
        "trivy",
        "fs",
        "--scanners",
        "vuln",
        "--include-dev-deps",
        "--list-all-pkgs",
        "--format",
        "json",
        "--exit-code",
        "0",
        "--timeout",
        "10m",
        "--ignorefile",
        str(output / "empty.ignore"),
        "--cache-dir",
        str(output / "cache"),
        "--output",
        str(output / "report.json"),
        str(target),
    ]
    with (output / "scanner.log").open("w", encoding="utf-8") as handle:
        result = subprocess.run(command, stdout=handle, stderr=subprocess.STDOUT, timeout=600, check=False)
    if result.returncode:
        log("error", "Dependency scanner failed; retained evidence is not a clean verdict")
        return 2
    log("info", "Dependency scan completed; the report evaluator proves package coverage and decides findings")
    return 0


def main(argv: list[str] | None = None) -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return scan(args.lock, args.output)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        log("error", f"Dependency scan could not complete: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
