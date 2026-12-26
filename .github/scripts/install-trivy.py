#!/usr/bin/env python3
"""Install the checksum-verified Trivy release for Linux amd64 and arm64 scan jobs.

Requires Python 3 and curl; reads only RUNNER_TEMP and GITHUB_PATH from the runner.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from ci_output import AUTHOR, HELP_URL, log, print_header

VERSION = "0.77.0"
# Official v0.77.0 release checksums, independently checked against publisher metadata.
ASSETS = {
    "x86_64": ("Linux-64bit", "c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6", 62),
    "aarch64": ("Linux-ARM64", "fd74c0251b136a68532f1cdbe38c3a52c2da1b4f11b0b81f643babfbc36ca595", 183),
}
MAX_ARCHIVE = 80 * 1024 * 1024
MAX_BINARY = 200 * 1024 * 1024
BASE_URL = f"https://github.com/aquasecurity/trivy/releases/download/v{VERSION}"


def asset(system: str, machine: str) -> tuple[str, str, int]:
    if system != "Linux" or machine not in ASSETS:
        raise ValueError("Trivy installer requires Linux x86_64 or aarch64")
    label, checksum, elf_machine = ASSETS[machine]
    return f"trivy_{VERSION}_{label}.tar.gz", checksum, elf_machine


def download(name: str, destination: Path) -> None:
    subprocess.run(
        [
            "curl",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--connect-timeout",
            "15",
            "--max-time",
            "180",
            "--max-filesize",
            str(MAX_ARCHIVE),
            "--output",
            str(destination),
            f"{BASE_URL}/{name}",
        ],
        check=True,
        timeout=190,
        capture_output=True,
    )


def unpack(archive: Path, destination: Path, checksum: str, elf_machine: int) -> None:
    if not 0 < archive.stat().st_size <= MAX_ARCHIVE:
        raise ValueError("Trivy archive is empty or exceeds the size limit")
    with archive.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    if digest != checksum:
        raise ValueError("Trivy archive SHA-256 does not match the reviewed release")
    with tarfile.open(archive, "r:gz") as bundle:
        members = []
        for member in bundle:
            path = Path(member.name)
            if path.is_absolute() or ".." in path.parts or member.issym() or member.islnk():
                raise ValueError("Trivy archive contains an unsafe member")
            if member.name == "trivy":
                members.append(member)
        if len(members) != 1 or not members[0].isfile() or not 0 < members[0].size <= MAX_BINARY:
            raise ValueError("Trivy archive must contain exactly one regular bounded trivy binary")
        with bundle.extractfile(members[0]) as source:
            header = source.read(20)
            if header[:6] != b"\x7fELF\x02\x01" or int.from_bytes(header[18:20], "little") != elf_machine:
                raise ValueError("Trivy binary ELF architecture does not match the runner")
            with destination.open("xb") as output:
                output.write(header)
                shutil.copyfileobj(source, output)
    destination.chmod(0o700)


def verify_version(binary: Path) -> None:
    result = subprocess.run([str(binary), "--version"], capture_output=True, text=True, check=True, timeout=15)
    if re.search(rf"^Version: {re.escape(VERSION)}$", result.stdout, re.MULTILINE) is None:
        raise ValueError("Trivy binary reports a different release version")
    for line in result.stdout.splitlines():
        log("info", line)


def install(parent: Path, machine: str) -> Path:
    name, checksum, elf_machine = asset(platform.system(), machine)
    work = Path(tempfile.mkdtemp(prefix="trivy-install-", dir=parent))
    installed = False
    try:
        archive = work / "release.tar.gz"
        download(name, archive)
        binary = work / "trivy"
        unpack(archive, binary, checksum, elf_machine)
        verify_version(binary)
        archive.unlink()
        installed = True
        return binary
    finally:
        if not installed:
            try:
                shutil.rmtree(work)
            except OSError as exc:
                log("warning", f"Trivy installer cleanup failed: {exc}")


def main() -> int:
    print_header(Path(__file__), __doc__.splitlines()[0], AUTHOR, HELP_URL)
    try:
        asset(platform.system(), platform.machine())
        if shutil.which("curl") is None:
            raise ValueError("Required tool 'curl' is missing")
        parent_text = os.environ.get("RUNNER_TEMP", "")
        if not parent_text or any(char in parent_text for char in "\r\n\x00"):
            raise ValueError("RUNNER_TEMP must name the existing job temporary directory on one line")
        parent = Path(parent_text)
        if not parent.is_absolute() or not parent.is_dir():
            raise ValueError("RUNNER_TEMP must name the existing absolute job temporary directory")
        channel = Path(os.environ["GITHUB_PATH"])
        binary = install(parent, platform.machine())
        with channel.open("a", encoding="utf-8") as handle:
            handle.write(str(binary.parent) + "\n")
        log("info", f"Verified Trivy {VERSION}: {binary}")
        return 0
    except (KeyError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        log("error", f"Trivy installation failed: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
