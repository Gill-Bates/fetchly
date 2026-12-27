#!/usr/bin/env python3
"""Validate source manifest admission and the complete required CI job results."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
from pathlib import Path

from ci_output import REPO_URL, log, print_header
from release_version import VERSION_RE

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"
REQUIRED_JOBS = (
    "ruff",
    "actionlint",
    "manifest",
    "source-scan",
    "workflow-security",
    "wheels",
    "python",
    "frontend",
    "container",
)


def manifest(root: Path) -> None:
    stale = [
        name
        for name in ("VERSION", "requirements.txt", "docs/requirements-docs.txt", "constraints.txt")
        if (root / name).exists()
    ]
    if stale:
        raise ValueError(f"Reintroduced manifests: {', '.join(stale)}; pyproject.toml is the single manifest")
    with (root / "pyproject.toml").open("rb") as handle:
        version = tomllib.load(handle)["project"]["version"]
    if not isinstance(version, str) or VERSION_RE.fullmatch(version) is None:
        raise ValueError("pyproject.toml version must have three components and an optional prerelease")
    log("info", f"pyproject.toml version: {version}")


def aggregate(raw: str, *, scope: str = "full") -> list[str]:
    results = json.loads(raw)
    if not isinstance(results, dict) or set(results) != set(REQUIRED_JOBS):
        raise ValueError("CI results do not contain the complete required job set")
    results = {
        name: value if isinstance(value, dict) and value.get("result") is not None else {"result": "failure"}
        for name, value in results.items()
    }
    if scope == "trivy-only":
        # This validated pre-wheel policy path must not build private wheels just to authorize their absence.
        return [
            name
            for name in REQUIRED_JOBS
            if results[name].get("result") != ("success" if name == "source-scan" else "skipped")
        ]
    if scope != "full":
        raise ValueError("Unknown required CI scope")
    if os.environ.get("CI_TOOLKIT_PHASE") == "bootstrap":
        failed = [name for name in REQUIRED_JOBS if results[name].get("result") != "success"]
        if failed:
            return failed
    from gillbates_ci_toolkit import aggregate_jobs

    return aggregate_jobs(results, required=REQUIRED_JOBS)


def main(argv: list[str] | None = None) -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("manifest", "aggregate"))
    args = parser.parse_args(argv)
    try:
        if args.command == "manifest":
            manifest(Path.cwd())
            return 0
        failed = aggregate(os.environ.get("CI_RESULTS", ""))
        if failed:
            raise ValueError(
                f"Required CI coverage failed or did not run: {', '.join(failed)}. "
                "Forks cannot run secret-dependent pytest; this is not a full CI pass."
            )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log("error", str(exc))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with Path(summary).open("a", encoding="utf-8") as handle:
                handle.write("### Required CI\nCoverage failed or did not run; see the gate diagnostics.\n")
        return 1
    log("info", "All required CI jobs succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
