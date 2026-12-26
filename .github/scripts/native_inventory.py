"""Validate librespeed provenance and independently read its embedded Go package inventory."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from trivy_report import ScanError

MODULE = "github.com/librespeed/speedtest-cli"
BINARY = "/usr/local/bin/librespeed-cli"
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"
DIGEST = r"[0-9a-f]{64}"


def read_json(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ScanError("native inventory missing, unsafe or larger than 1 MiB")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ScanError("native inventory is not an object")
    return data


def validate(record: dict) -> None:
    version, architecture = record.get("version"), record.get("architecture")
    if (
        record.get("name") != "librespeed-cli"
        or not isinstance(version, str)
        or re.fullmatch(VERSION, version) is None
        or architecture not in ("amd64", "arm64")
        or record.get("path") != BINARY
        or record.get("source_url")
        != f"https://github.com/librespeed/speedtest-cli/releases/download/v{version}/"
        f"librespeed-cli_{version}_linux_{architecture}.tar.gz"
    ):
        raise ScanError("unsupported native component or malformed provenance")
    for key in ("sha256", "archive_sha256"):
        if not isinstance(record.get(key), str) or re.fullmatch(DIGEST, record[key]) is None:
            raise ScanError("malformed native component digest")


def digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 64 * 1024 * 1024:
        raise ScanError("native binary missing, unsafe or larger than 64 MiB")
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def verify_bytes(record: dict, binary: Path) -> None:
    validate(record)
    if digest(binary) != record["sha256"]:
        raise ScanError("shipped native bytes differ from build provenance")


def go_packages(text: str, record: dict) -> list[dict]:
    validate(record)
    if not isinstance(text, str):
        raise ScanError("missing Go runtime build identity")
    lines = text.splitlines()
    if not lines or (match := re.fullmatch(r".+: go(" + VERSION + r")", lines[0])) is None:
        raise ScanError("missing Go runtime build identity")
    packages = {"stdlib": {"name": "stdlib", "version": f"v{match[1]}"}}
    settings = {}
    root_found = False
    for line in lines[1:]:
        fields = line.strip().split("\t")
        if fields[0] == "path":
            if len(fields) != 2 or fields[1] != "command-line-arguments":
                raise ScanError("unexpected native Go build path")
        elif fields[0] == "dep":
            if len(fields) not in (3, 4):
                raise ScanError("malformed embedded Go dependency")
            _, name, version, *checksum = fields
            if name == MODULE and version == "(devel)":
                root_found = True
                version = f"v{record['version']}"
            elif (
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./_~-]*", name)
                or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.+-]+)?", version)
                or not checksum
                or not re.fullmatch(r"h1:[A-Za-z0-9+/]{43}=", checksum[0])
            ):
                raise ScanError("unsupported embedded Go dependency identity")
            if name in packages:
                raise ScanError("duplicate embedded Go dependency")
            packages[name] = {"name": name, "version": version}
        elif fields[0] == "build":
            if len(fields) != 2 or "=" not in fields[1]:
                raise ScanError("malformed native Go build setting")
            key, value = fields[1].split("=", 1)
            if key in settings:
                raise ScanError("duplicate native Go build setting")
            settings[key] = value
        else:
            raise ScanError("unsupported Go build metadata or dependency replacement")
    if not root_found or len(packages) < 3:
        raise ScanError("missing librespeed module or embedded dependency coverage")
    if any(
        settings.get(key) != value
        for key, value in {"GOOS": "linux", "GOARCH": record["architecture"], "CGO_ENABLED": "0"}.items()
    ):
        raise ScanError("native Go build platform or static boundary differs")
    return sorted(packages.values(), key=lambda item: item["name"])


def inventory(record: dict, binary: Path, scan_binary: Path, upx: str, go: str) -> dict:
    verify_bytes(record, binary)
    original = binary.read_bytes()
    scan_binary.write_bytes(original)
    result = subprocess.run([upx, "-d", str(scan_binary)], capture_output=True, text=True, timeout=60, check=True)
    build = subprocess.run(
        [go, "version", "-m", str(scan_binary)], capture_output=True, text=True, timeout=30, check=True
    )
    unpacked = digest(scan_binary)
    if unpacked == record["sha256"] or binary.read_bytes() != original:
        raise ScanError("native decompression did not preserve the shipped source")
    return {
        **record,
        "scan_sha256": unpacked,
        "packages": go_packages(build.stdout, record),
        "go_buildinfo": build.stdout,
        "upx_log": result.stdout,
    }


def sbom(record: dict) -> dict:
    validate(record)
    if not isinstance(record.get("scan_sha256"), str) or re.fullmatch(DIGEST, record["scan_sha256"]) is None:
        raise ScanError("missing decompressed scan identity")
    expected = go_packages(record.get("go_buildinfo", ""), record)
    if record.get("packages") != expected:
        raise ScanError("native package inventory differs from embedded build metadata")
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "components": [
            {
                "type": "library",
                "bom-ref": f"pkg:golang/{item['name']}@{item['version']}",
                "name": item["name"],
                "version": item["version"],
                "purl": f"pkg:golang/{item['name']}@{item['version']}",
            }
            for item in expected
        ],
    }
