#!/usr/bin/env python3
#
# tools/pyproject-deps.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Print one dependency group from pyproject.toml as a pip requirements list.

pyproject.toml replaced requirements.txt and docs/requirements-docs.txt, but a
few consumers still need a flat file of one extra: the lint job and the docs
workflow. Tests, the UI audit and the image install the export of uv.lock instead.

    python tools/pyproject-deps.py            # [project] dependencies
    python tools/pyproject-deps.py docs       # [project.optional-dependencies] docs
    python tools/pyproject-deps.py dev        # ... dev

    # The web stack without the multi-gigabyte audio toolchain, with or without the dev tooling:
    python tools/pyproject-deps.py --profile web
    python tools/pyproject-deps.py --profile ci
    # Without the private gillbates-* packages, which need access to their repository:
    python tools/pyproject-deps.py --profile ci --without-private
    python tools/pyproject-deps.py \
        --exclude torch --exclude torchaudio --exclude beat-this --exclude essentia
"""

from __future__ import annotations

import argparse
import io
import sys
import tomllib
from pathlib import Path

_PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"
__author__ = "Gill-Bates"
HELP_URL = "https://github.com/Gill-Bates/fetchly/blob/main/tools/pyproject-deps.py"
# The suite never imports these, and torchaudio resolved from PyPI drags in the CUDA torch build.
_AUDIO_TOOLCHAIN = ("torch", "torchaudio", "beat-this", "essentia")


def requirement_name(requirement: str) -> str:
    """Return the bare distribution name of a PEP 508 requirement string."""
    name = requirement.strip()
    for separator in ("@", "[", ";", "=", "<", ">", "!", "~", " "):
        name = name.split(separator, 1)[0]
    return name.strip().lower().replace("_", "-")


def collect(group: str | None, pyproject: Path) -> list[str]:
    """Return the dependency list for *group*, or the runtime list when None."""
    with pyproject.open("rb") as handle:
        data = tomllib.load(handle)

    project = data.get("project", {})
    if group is None:
        deps = project.get("dependencies")
        label = "[project] dependencies"
    else:
        deps = project.get("optional-dependencies", {}).get(group)
        label = f"[project.optional-dependencies] {group}"

    if deps is None:
        available = sorted(project.get("optional-dependencies", {}))
        raise SystemExit(f"{pyproject}: no {label}. Known extras: {', '.join(available) or 'none'}")
    return list(deps)


def main() -> int:
    """Write the requested dependency group to stdout, one requirement per line."""
    sys.path.insert(0, str(_PYPROJECT.parent / ".github/scripts"))
    from ci_output import print_header

    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True)
    print_header(Path(__file__), __doc__.splitlines()[0], __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "group",
        nargs="?",
        default=None,
        help="optional-dependencies extra to print; omit for the runtime dependencies",
    )
    parser.add_argument(
        "--profile",
        choices=("web", "ci"),
        help="web: runtime dependencies without the audio toolchain; ci: web plus the dev extra",
    )
    parser.add_argument(
        "--pyproject",
        type=Path,
        default=_PYPROJECT,
        help=f"path to pyproject.toml (default: {_PYPROJECT})",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="NAME",
        help="drop this distribution from the output; repeatable",
    )
    parser.add_argument(
        "--without-private",
        action="store_true",
        help="drop the private gillbates-* packages; the caller installs their prebuilt wheels",
    )
    args = parser.parse_args()
    if args.profile and (args.group or args.exclude):
        parser.error("--profile cannot be combined with a group or --exclude")

    excluded = {name.strip().lower().replace("_", "-") for name in args.exclude}
    requirements = collect(args.group, args.pyproject)
    if args.profile:
        excluded = set(_AUDIO_TOOLCHAIN)
        requirements = collect(None, args.pyproject)
        if args.profile == "ci":
            requirements = collect("dev", args.pyproject) + requirements
    unknown = excluded - {requirement_name(r) for r in requirements}
    if unknown:
        raise SystemExit(f"--exclude names nothing in the manifest: {', '.join(sorted(unknown))}")

    for requirement in requirements:
        name = requirement_name(requirement)
        if args.without_private and name.startswith("gillbates-"):
            continue
        if name not in excluded:
            print(requirement)
    return 0


if __name__ == "__main__":
    sys.exit(main())
