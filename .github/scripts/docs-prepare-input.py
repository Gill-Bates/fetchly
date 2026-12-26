#!/usr/bin/env python3
"""Copy documentation and revision history into the isolated job build directory."""

import os
import shutil
import sys
from pathlib import Path

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def prepare(source: Path, runner: Path) -> Path:
    work = runner.resolve() / "docs-build"
    if work.is_relative_to(source.resolve()):
        raise ValueError("Documentation build input must stay outside checkout")
    work.mkdir(parents=True, exist_ok=True)
    for name in ("docs", ".git"):
        shutil.copytree(source / name, work / name, symlinks=True, dirs_exist_ok=True)
    shutil.copy2(source / "zensical.toml", work / "zensical.toml")
    shutil.copy2(source / "CHANGELOG.md", work / "docs/changelog.md")
    shutil.copy2(source / "LICENSE", work / "docs/license.md")
    return work


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    try:
        prepare(Path.cwd(), Path(os.environ["RUNNER_TEMP"]))
    except (OSError, ValueError, KeyError) as exc:
        log("error", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
