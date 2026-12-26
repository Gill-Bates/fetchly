#!/usr/bin/env python3
"""Summarise report-only UI findings without treating skipped views as passing."""

import os
import re
import sys
from pathlib import Path

from ci_output import REPO_URL, log, neutralize, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def summary(text: str, browsers: str) -> str:
    if not text:
        return "No audit log - the run did not get as far as opening a page.\n"
    lines = text.splitlines()
    views = [
        line for line in lines if re.match(r"^(PASS|FAIL|SKIP|Totals|UI health|Hard-blocked|Engine unavailable:)", line)
    ]
    output = [
        f"## UI audit ({neutralize(browsers)})",
        "",
        "SKIP is not a pass: the view never ran - a missing engine, a",
        "disabled login, or an empty database with no job to open.",
        "",
        "```",
        *(neutralize(line).replace("`", "'") for line in views or ["no per-view lines in the log"]),
        "```",
    ]
    for title, selected in (
        ("Engines that did not run", [line for line in lines if line.startswith("Engine unavailable:")]),
        ("Failures", [line for line in lines if "hard:" in line]),
    ):
        if selected:
            output.extend(
                [f"### {title}", "", "```", *(neutralize(line).replace("`", "'") for line in selected), "```"]
            )
    return "\n".join(output) + "\n"


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    try:
        audit = Path(os.environ["AUDIT_LOG"])
        text = audit.read_text(encoding="utf-8") if audit.exists() else ""
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as handle:
            handle.write(summary(text, os.environ["UI_LINT_BROWSERS"]))
    except (OSError, ValueError, KeyError) as exc:
        log("error", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
