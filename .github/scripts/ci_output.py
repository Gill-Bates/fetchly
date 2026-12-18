#!/usr/bin/env python3
#
# .github/scripts/ci_output.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Shared header and level output for the CI tools in this directory."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

REPO_URL = "https://github.com/Gill-Bates/fetchly"


def neutralize(text: str) -> str:
    """Keep untrusted text on one line and break workflow command tokens."""
    text = " ".join(str(text).splitlines())
    text = text.replace("##[", "## [")
    return re.sub(r"^(\s*)::", r"\1: :", text)


def format_line(level: str, message: str, *, github: bool) -> str:
    """Return one log line that carries its level once."""
    text = neutralize(message)
    if level == "info":
        return text
    if github:
        return f"::{level}::{text}"
    return f"{level.upper()}: {text}"


def log(level: str, message: str) -> None:
    """Print one line to stderr; stdout stays reserved for the tool's data."""
    github = os.environ.get("GITHUB_ACTIONS") == "true"
    sys.stderr.write(format_line(level, message, github=github) + "\n")
    sys.stderr.flush()


def write_outputs(values: dict[str, str]) -> None:
    """Print key=value lines and append them to GITHUB_OUTPUT when it is set.

    A value with a line break would start a second assignment, so it is refused.
    """
    for key, value in values.items():
        if "\n" in value or "\r" in value or "=" in key or not key:
            raise ValueError(f"Refusing to write output '{key}': not a single line")
    lines = [f"{key}={value}" for key, value in values.items()]
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with Path(target).open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    for line in lines:
        sys.stdout.write(line + "\n")
    sys.stdout.flush()


def print_header(script: Path, description: str, author: str, help_url: str) -> None:
    """Print the script header to stderr before the script parses its arguments."""
    commit = os.environ.get("GITHUB_SHA") or "unknown"
    log("info", f"Script: {script.name}")
    log("info", f"Description: {description}")
    log("info", f"Version: {commit}")
    log("info", f"Source: {script.parent.name}/{script.name}")
    log("info", f"Author: {author}")
    log("info", f"Help: {help_url}")
