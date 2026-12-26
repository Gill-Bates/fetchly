#!/usr/bin/env python3
#
# .github/scripts/ci_output.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Shared header and level output for the CI tools in this directory."""

from __future__ import annotations

import argparse
import io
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
    if os.environ.get("CI_TOOLKIT_PHASE") != "bootstrap":
        from gillbates_ci_toolkit import neutralize as toolkit_neutralize

        return toolkit_neutralize(str(text))
    return bootstrap_neutralize(text)


def bootstrap_neutralize(text: str) -> str:
    """The pre-wheel bootstrap cannot import the artifact it is about to produce."""
    text = " ".join(str(text).splitlines())
    text = text.replace("##vso[", "## vso[").replace("##[", "## [")
    return re.sub(r"^(\s*)::", r"\1: :", text)


def format_line(level: str, message: str, *, github: bool) -> str:
    """Return one log line that carries its level once."""
    if os.environ.get("CI_TOOLKIT_PHASE") != "bootstrap":
        from gillbates_ci_toolkit import PipelineOutput

        stream = io.StringIO()
        PipelineOutput(platform="github" if github else "plain", stream=stream).log(level, message)
        return stream.getvalue().removesuffix("\n")
    text = neutralize(message)
    if level == "info":
        return text
    if github:
        return f"::{level}::{text}"
    return f"{level.upper()}: {text}"


def log(level: str, message: str) -> None:
    """Print one line to stderr; stdout stays reserved for the tool's data."""
    if os.environ.get("CI_TOOLKIT_PHASE") != "bootstrap":
        from gillbates_ci_toolkit import PipelineOutput

        PipelineOutput(stream=sys.stderr).log(level, message)
        return
    github = os.environ.get("GITHUB_ACTIONS") == "true"
    sys.stderr.write(format_line(level, message, github=github) + "\n")
    sys.stderr.flush()


def write_outputs(values: dict[str, str]) -> None:
    """Print key=value lines and append them to GITHUB_OUTPUT when it is set.

    A value with a line break would start a second assignment, so it is refused.
    """
    if os.environ.get("CI_TOOLKIT_PHASE") != "bootstrap":
        from gillbates_ci_toolkit import PipelineOutput

        output = PipelineOutput(platform="plain")
        target = os.environ.get("GITHUB_OUTPUT")
        if target:
            output.write_outputs(values, destination=Path(target))
        output.write_outputs(values)
        return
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
    commit = git_value(script, "rev-parse", "HEAD")
    source = git_value(script, "ls-files", "--full-name", "--", script.name)
    if commit is None:
        commit, source = action_provenance(script)
    log("info", f"Script: {script.name}")
    log("info", f"Description: {description}")
    log("info", f"Version: {commit}")
    log("info", f"Source: {source or 'unknown'}")
    log("info", f"Author: {author}")
    log("info", f"Help: {help_url}")


def action_provenance(script: Path) -> tuple[str, str]:
    """Only the same-repository action's bundled scripts may use its running-commit identity."""
    root = os.environ.get("CI_SCRIPT_ROOT", "")
    repository = os.environ.get("CI_SCRIPT_REPOSITORY", "")
    sha = os.environ.get("CI_SCRIPT_SHA", "")
    if not root or not repository or repository != os.environ.get("GITHUB_REPOSITORY"):
        return "unknown", "unknown"
    if re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", sha) is None:
        return "unknown", "unknown"
    try:
        relative = script.relative_to(Path(root).resolve())
    except ValueError:
        return "unknown", "unknown"
    return f"{sha} (from same-repository action)", f".github/{relative.as_posix()}"


def bootstrap() -> int:
    print_agent_banner()
    tools = os.environ.get("CI_REQUIRED_TOOLS", "git,bash").split(",")
    if any(re.fullmatch(r"[A-Za-z0-9._-]+", tool) is None for tool in tools):
        log("error", "Required tools must be a comma-separated list of tool names")
        return 1
    missing = [tool for tool in tools if shutil.which(tool) is None]
    for tool in missing:
        log("error", f"Required tool '{tool}' is missing")
    if missing:
        return 1
    temp = os.environ.get("RUNNER_TEMP", "")
    if not temp or "\n" in temp or "\r" in temp or not Path(temp).is_dir():
        log("error", "RUNNER_TEMP must name the existing job temporary directory")
        return 1
    with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as handle:
        handle.write("".join(f"{key}={temp}\n" for key in ("TMPDIR", "TMP", "TEMP")))
        handle.write("PYTHONDONTWRITEBYTECODE=1\n")
        handle.write("CI_TOOLKIT_PHASE=bootstrap\n")
    return 0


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


def main() -> int:
    if sys.argv[1:] == ["--bootstrap"]:
        os.environ["CI_TOOLKIT_PHASE"] = "bootstrap"
    print_header(Path(__file__), __doc__.splitlines()[0], AUTHOR, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", action="store_true")
    args = parser.parse_args()
    if args.bootstrap:
        return bootstrap()
    print_agent_banner()
    return 0


if __name__ == "__main__":
    sys.exit(main())
