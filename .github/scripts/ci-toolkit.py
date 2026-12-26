#!/usr/bin/env python3
"""Require the locked compiled CI toolkit before running post-wheel consumer steps."""

from __future__ import annotations

import importlib
import importlib.machinery
import json
import os
import sys
import tomllib
from importlib.metadata import distribution
from pathlib import Path

from ci_output import REPO_URL, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def require_compiled_toolkit(lock: Path) -> dict[str, str]:
    """Reject missing, source-installed or differently versioned tooling; no source fallback exists."""
    packages = tomllib.loads(lock.read_text(encoding="utf-8"))["package"]
    expected = [package for package in packages if package["name"] == "gillbates-ci-toolkit"]
    if len(expected) != 1:
        raise ValueError("uv.lock must contain exactly one CI toolkit")
    package = distribution("gillbates-ci-toolkit")
    if package.version != expected[0]["version"]:
        raise ValueError("Installed CI toolkit version differs from uv.lock")
    direct = json.loads(package.read_text("direct_url.json") or "{}")
    if "archive_info" not in direct or not direct.get("url", "").endswith(".whl"):
        raise ValueError("CI toolkit must be installed from the verified wheel artifact")
    for name in ("output", "gates", "scan", "artifacts", "provenance", "cli"):
        module = importlib.import_module(f"gillbates_ci_toolkit.{name}")
        if not any(str(module.__file__).endswith(suffix) for suffix in importlib.machinery.EXTENSION_SUFFIXES):
            raise ValueError("CI toolkit must contain native modules, not implementation sources")
    return {"version": package.version, "source_commit": expected[0]["source"]["git"].rsplit("#", 1)[1]}


def main() -> int:
    from gillbates_ci_toolkit import PipelineOutput, validate_version

    output = PipelineOutput()
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    try:
        identity = require_compiled_toolkit(SCRIPT.parents[2] / "uv.lock")
        validate_version(identity["version"])
        target = os.environ.get("GITHUB_ENV")
        if target:
            output.write_outputs({"CI_TOOLKIT_PHASE": "ready"}, destination=Path(target))
    except (OSError, ValueError, KeyError, ImportError) as exc:
        output.log("error", str(exc), report=True)
        return 1
    output.log("info", "Locked compiled CI toolkit is ready")
    sys.stdout.write(json.dumps(identity, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
