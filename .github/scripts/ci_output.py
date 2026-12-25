#!/usr/bin/env python3
#
# .github/scripts/ci_output.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Shared header and level output for the CI tools in this directory."""

from __future__ import annotations

import ipaddress
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

REPO_URL = "https://github.com/Gill-Bates/fetchly"
AUTHOR = "Gill-Bates"
HELP_URL = f"{REPO_URL}/tree/main/.github/scripts"
RFC1918 = tuple(ipaddress.ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
MASKED = "masked (not an RFC 1918 address)"
PROCESS_ERRORS = (OSError, subprocess.SubprocessError)


def neutralize(text: str) -> str:
    """Keep untrusted text on one line and break workflow command tokens."""
    text = " ".join(str(text).splitlines())
    text = text.replace("##vso[", "## vso[").replace("##[", "## [")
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
    script = script.resolve()
    commit = git_value(script, "rev-parse", "HEAD") or "unknown"
    source = git_value(script, "ls-files", "--full-name", "--", script.name) or "unknown"
    log("info", f"Script: {script.name}")
    log("info", f"Description: {description}")
    log("info", f"Version: {commit}")
    log("info", f"Source: {source}")
    log("info", f"Author: {author}")
    log("info", f"Help: {help_url}")


def git_value(script: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(script.parent), *args], capture_output=True, text=True, timeout=10, check=False
        )
    except PROCESS_ERRORS:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def mask_address(address: str) -> str:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return MASKED
    return address if any(parsed in network for network in RFC1918) else MASKED


def private_addresses() -> list[str] | None:
    try:
        import psutil
    except ImportError:
        return None
    try:
        addresses = {
            entry.address
            for entries in psutil.net_if_addrs().values()
            for entry in entries
            if entry.family in (socket.AF_INET, socket.AF_INET6)
        }
    except OSError:
        return None
    return sorted({mask_address(address) for address in addresses})


def outbound_address() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            # UDP connect selects a local route without sending a datagram.
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
    except OSError:
        return "not available"
    return "not available" if ipaddress.ip_address(address).is_unspecified else mask_address(address)


def print_agent_banner() -> None:
    log("info", "========== Agent Network Information ==========")
    log("info", f"Hostname: {socket.gethostname()}")
    log("info", f"OS: {platform.platform()}")
    log("info", f"Python: {platform.python_version()} ({platform.python_implementation()})")
    pwsh = shutil.which("pwsh")
    if pwsh:
        try:
            result = subprocess.run(
                [
                    pwsh,
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    '$PSVersionTable.PSVersion.ToString() + " (" + $PSVersionTable.PSEdition + ")"',
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except PROCESS_ERRORS:
            result = None
        if result is not None and result.returncode == 0 and result.stdout.strip():
            log("info", f"PowerShell: {result.stdout.strip()}")
    addresses = private_addresses()
    for address in addresses or ["not available (interface enumeration unavailable or empty)"]:
        log("info", f"Agent Private IP: {address}")
    log("info", f"Agent Outbound IP: {outbound_address()}")


if __name__ == "__main__":
    print_header(Path(__file__), __doc__.splitlines()[0], AUTHOR, HELP_URL)
    print_agent_banner()
