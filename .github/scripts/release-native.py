#!/usr/bin/env python3
"""Scan byte-bound librespeed Go components without modifying the shipped compressed binary."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ci_output import REPO_URL, log, print_header
from native_evaluator import RESIDUAL, evaluate
from native_inventory import BINARY, inventory, read_json, sbom, validate
from trivy_report import ScanError, check_scanner_log, load_report

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=120).stdout.strip()


def prepare(image_id: str, output: Path, upx: str, go: str) -> None:
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise ScanError("invalid image ID")
    output.mkdir(parents=True, exist_ok=True)
    temporary = None
    container = docker("create", "--network", "none", "--entrypoint", "/bin/true", image_id)
    if not re.fullmatch(r"[0-9a-f]{64}", container):
        raise ScanError("invalid container ID")
    try:
        temporary = Path(tempfile.mkdtemp(prefix="release-native-"))
        docker("cp", f"{container}:/usr/share/fetchly/components/librespeed.json", str(temporary / "record.json"))
        record = read_json(temporary / "record.json")
        validate(record)
        binary = temporary / "compressed"
        docker("cp", f"{container}:{BINARY}", str(binary))
        record = inventory(record, binary, temporary / "uncompressed", upx, go)
        record["image_id"] = image_id
        (output / "inventory.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        (output / "sbom.cdx.json").write_text(json.dumps(sbom(record), indent=2) + "\n", encoding="utf-8")
    finally:
        try:
            docker("rm", container)
        except (OSError, subprocess.SubprocessError) as exc:
            log("warning", f"Native container cleanup failed: {exc}")
        if temporary is not None:
            try:
                shutil.rmtree(temporary)
            except OSError as exc:
                log("warning", f"Native temporary cleanup failed: {exc}")


def scan(output: Path, trivy: str, cache: Path) -> None:
    record = read_json(output / "inventory.json")
    if read_json(output / "sbom.cdx.json") != sbom(record):
        raise ScanError("native SBOM differs from embedded inventory")
    command = [
        trivy,
        "sbom",
        "--config",
        "",
        "--cache-dir",
        str(cache),
        "--scanners",
        "vuln",
        "--list-all-pkgs",
        "--ignorefile",
        "",
        "--format",
        "json",
        "--output",
        str(output / "trivy.json"),
        "--no-progress",
        str(output / "sbom.cdx.json"),
    ]
    environment = {key: value for key, value in os.environ.items() if not key.startswith("TRIVY_")}
    with (output / "trivy.log").open("w", encoding="utf-8") as handle:
        result = subprocess.run(
            command, env=environment, stdout=handle, stderr=subprocess.STDOUT, timeout=600, check=False
        )
    (output / "scanner-exit.txt").write_text(f"{result.returncode}\n", encoding="utf-8")
    if result.returncode:
        raise ScanError("native scanner failed; full log retained")


def judge(image_id: str, output: Path, ignores: Path) -> int:
    if (output / "scanner-exit.txt").read_text(encoding="utf-8") != "0\n":
        raise ScanError("native scan has no successful completion record")
    check_scanner_log(output / "trivy.log", ("Vulnerability scanning is enabled", "Detecting vulnerabilities"))
    record = read_json(output / "inventory.json")
    if read_json(output / "sbom.cdx.json") != sbom(record):
        raise ScanError("scanned native SBOM differs from embedded inventory")
    return evaluate(record, load_report(output / "trivy.json"), image_id, str(output / "sbom.cdx.json"), ignores)


def main() -> int:
    print_header(SCRIPT, (__doc__ or "").splitlines()[0], __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "scan", "evaluate"))
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--upx", default="upx")
    parser.add_argument("--go", default="go")
    parser.add_argument("--trivy", default="trivy")
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--ignorefile", type=Path, default=Path(".trivyignore"))
    args = parser.parse_args()
    code = 2
    try:
        if args.command == "prepare":
            prepare(args.image_id, args.output, args.upx, args.go)
        elif args.command == "scan":
            if args.cache_dir is None:
                raise ScanError("native scan requires --cache-dir outside the checkout")
            scan(args.output, args.trivy, args.cache_dir)
        else:
            code = judge(args.image_id, args.output, args.ignorefile)
            return code
        code = 0
        return code
    except (ScanError, OSError, ValueError, subprocess.SubprocessError) as exc:
        log("error", f"Native gate infrastructure failure: {exc}")
        return 2
    finally:
        if args.command == "evaluate":
            status = f"Native Go component gate: exit {code}\n{RESIDUAL}\n"
            if args.output.is_dir():
                (args.output / "status.txt").write_text(status, encoding="utf-8")
            summary = os.environ.get("GITHUB_STEP_SUMMARY")
            if summary:
                with Path(summary).open("a", encoding="utf-8") as handle:
                    handle.write(f"### Native Go component gate\n\n{status}\n")


if __name__ == "__main__":
    sys.exit(main())
