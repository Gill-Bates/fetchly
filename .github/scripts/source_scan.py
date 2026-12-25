#!/usr/bin/env python3
"""Scan project sources with Trivy and retain the complete report and scanner log."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"

# These are local state, dependency caches and generated output, not project source.
SKIP_DIRS = ".git,.agents,.venv,node_modules,__pycache__,.pytest_cache,.ruff_cache,data,site,wheels"


def main(argv: list[str] | None = None) -> int:
    print_header(SCRIPT, (__doc__ or "").strip(), __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    source = args.source.resolve()
    output = args.output.resolve()
    if not (source / "docker/Dockerfile").is_file():
        log("error", "Source scan requires the project Dockerfile; no target was scanned.")
        return 2
    if output == source or source in output.parents:
        log("error", "Source scan output must be outside the checkout.")
        return 2
    output.mkdir(parents=True, exist_ok=True)
    command = [
        "trivy",
        "fs",
        "--scanners",
        "secret,misconfig",
        "--misconfig-scanners",
        "dockerfile",
        "--include-non-failures",
        "--timeout",
        "10m",
        "--format",
        "json",
        "--exit-code",
        "0",
        "--ignorefile",
        str(output / "empty.ignore"),
        "--cache-dir",
        str(output / "cache"),
        "--skip-dirs",
        SKIP_DIRS,
        "--output",
        str(output / "report.json"),
        str(source),
    ]
    (output / "empty.ignore").write_text("", encoding="utf-8")
    try:
        with (output / "scanner.log").open("w", encoding="utf-8") as handle:
            result = subprocess.run(command, stdout=handle, stderr=subprocess.STDOUT, timeout=600, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log("error", f"Source scanner could not complete ({exc.__class__.__name__}).")
        return 2
    if result.returncode:
        log("error", "Source scanner failed; retained output is not a clean verdict.")
        return 2
    log("info", "Source scan completed; the report evaluator decides the blocking verdict.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
