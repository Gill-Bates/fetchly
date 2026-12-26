#!/usr/bin/env python3
"""Install checksum-verified UPX for native inventory; require the runner's Go metadata reader."""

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

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"
VERSION = "5.3.1"
# Official v5.3.1 release asset digests; each binary is statically linked.
ASSETS = {
    "x86_64": ("amd64", "a559745c9de96101f77cab4a71c396556181b748fcade73e51cc5a6268dcecad", 62),
    "aarch64": ("arm64", "e227cff8f0458b9754c9fa8747d094237b34be0ad5466d6fc89d7cee542963a8", 183),
}


def unpack(archive: Path, destination: Path, checksum: str, member_name: str, machine: int) -> None:
    if not 0 < archive.stat().st_size <= 4 * 1024 * 1024:
        raise ValueError("UPX archive exceeds its size boundary")
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != checksum:
            raise ValueError("UPX archive SHA-256 differs from the official release")
    with tarfile.open(archive, "r:xz") as bundle:
        selected = []
        for member in bundle:
            path = Path(member.name)
            if path.is_absolute() or ".." in path.parts or member.issym() or member.islnk():
                raise ValueError("UPX archive contains an unsafe member")
            if member.name == member_name:
                selected.append(member)
        if len(selected) != 1 or not selected[0].isfile() or not 0 < selected[0].size <= 8 * 1024 * 1024:
            raise ValueError("UPX archive has no unique bounded regular binary")
        with bundle.extractfile(selected[0]) as source:
            header = source.read(20)
            if header[:6] != b"\x7fELF\x02\x01" or int.from_bytes(header[18:20], "little") != machine:
                raise ValueError("UPX ELF architecture differs from the runner")
            with destination.open("xb") as output:
                output.write(header)
                shutil.copyfileobj(source, output)
    destination.chmod(0o700)


def install(parent: Path) -> Path:
    if platform.system() != "Linux" or platform.machine() not in ASSETS:
        raise ValueError("Native inventory requires Linux x86_64 or aarch64")
    for tool in ("go", "curl"):
        if shutil.which(tool) is None:
            raise ValueError(f"Required native inventory tool '{tool}' is missing")
    subprocess.run(["go", "version"], check=True, timeout=15, capture_output=True)
    arch, checksum, machine = ASSETS[platform.machine()]
    name = f"upx-{VERSION}-{arch}_linux"
    work = Path(tempfile.mkdtemp(prefix="native-tools-", dir=parent))
    installed = False
    try:
        archive = work / "release.tar.xz"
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
                "120",
                "--max-filesize",
                str(4 * 1024 * 1024),
                "--output",
                str(archive),
                f"https://github.com/upx/upx/releases/download/v{VERSION}/{name}.tar.xz",
            ],
            check=True,
            timeout=130,
            capture_output=True,
        )
        binary = work / "upx"
        unpack(archive, binary, checksum, f"{name}/upx", machine)
        result = subprocess.run([str(binary), "--version"], check=True, timeout=15, capture_output=True, text=True)
        if re.search(rf"^upx {re.escape(VERSION)}(?:\s|$)", result.stdout, re.MULTILINE) is None:
            raise ValueError("UPX binary reports a different release")
        archive.unlink()
        installed = True
        return binary
    finally:
        if not installed:
            try:
                shutil.rmtree(work)
            except OSError as exc:
                log("warning", f"Native tools cleanup failed: {exc}")


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    try:
        text = os.environ["RUNNER_TEMP"]
        parent = Path(text)
        if any(char in text for char in "\r\n\x00") or not parent.is_absolute() or not parent.is_dir():
            raise ValueError("RUNNER_TEMP must name the existing absolute job directory on one line")
        binary = install(parent)
        with Path(os.environ["GITHUB_PATH"]).open("a", encoding="utf-8") as target:
            target.write(str(binary.parent) + "\n")
        log("info", f"Verified UPX {VERSION}; Go is used only for version -m metadata")
        return 0
    except (OSError, ValueError, KeyError, tarfile.TarError, subprocess.SubprocessError) as exc:
        log("error", f"Native tools installation failed: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
