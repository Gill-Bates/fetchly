#!/usr/bin/env python3
"""Bind WaveSurfer bundle bytes to an npm SBOM and gate its complete Trivy report.

This owner covers only wavesurfer.js and its regions plugin, not native static libraries.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from ci_output import REPO_URL, log, print_header
from trivy_report import ScanError, collect_findings, load_ignores, load_report, prove_artifact, verdict_line

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"
FILES = ("wavesurfer.esm.js", "plugins/regions.esm.js")
RESIDUAL = "Native FFmpeg/FFprobe, Essentia and linked libraries, Deno and librespeed-cli are not covered by this gate."


def read_json(path: Path) -> dict:
    if path.stat().st_size > 1024 * 1024:
        raise ScanError("component record exceeds 1 MiB")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ScanError("component record is not an object")
    return data


def validate(record: dict) -> str:
    version = record.get("version")
    if (
        record.get("name") != "wavesurfer.js"
        or not isinstance(version, str)
        or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
        or record.get("source_url") != f"https://unpkg.com/wavesurfer.js@{version}"
    ):
        raise ScanError("unsupported or malformed component identity")
    files = record.get("files")
    if not isinstance(files, list) or len(files) != len(FILES):
        raise ScanError("missing component file coverage")
    for item, expected in zip(files, FILES, strict=True):
        if (
            not isinstance(item, dict)
            or item.get("path") != expected
            or not isinstance(item.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
        ):
            raise ScanError("malformed component file identity")
    return version


def verify_bytes(record: dict, root: Path) -> None:
    validate(record)
    for item in record["files"]:
        path = root / item["path"]
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ScanError("component bytes missing or not a regular file")
        with path.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if digest != item["sha256"]:
            raise ScanError("component bytes differ from the build record")


def sbom(record: dict) -> dict:
    version = validate(record)
    purl = f"pkg:npm/wavesurfer.js@{version}"
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "components": [
            {
                "type": "library",
                "bom-ref": purl,
                "name": record["name"],
                "version": version,
                "purl": purl,
                "externalReferences": [{"type": "distribution", "url": record["source_url"]}],
            }
        ],
    }


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=120).stdout.strip()


def prepare(image_id: str, output: Path) -> None:
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise ScanError("invalid image ID")
    output.mkdir(parents=True, exist_ok=True)
    container = docker("create", "--network", "none", "--entrypoint", "/bin/true", image_id)
    if not re.fullmatch(r"[0-9a-f]{64}", container):
        raise ScanError("invalid container ID")
    try:
        with tempfile.TemporaryDirectory(prefix="release-components-") as temporary:
            root = Path(temporary)
            docker("cp", f"{container}:/usr/share/fetchly/components/wavesurfer.json", str(root / "record.json"))
            record = read_json(root / "record.json")
            validate(record)
            for relative in FILES:
                destination = root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                docker("cp", f"{container}:/app/app/static/vendor/wavesurfer/dist/{relative}", str(destination))
            verify_bytes(record, root)
            record["image_id"] = image_id
            (output / "inventory.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
            (output / "sbom.cdx.json").write_text(json.dumps(sbom(record), indent=2) + "\n", encoding="utf-8")
    finally:
        try:
            docker("rm", container)
        except (OSError, subprocess.SubprocessError) as exc:
            log("warning", f"Component container cleanup failed: {exc}")


def evaluate(record: dict, report: dict, image_id: str, artifact: str, ignores: Path) -> int:
    version = validate(record)
    if record.get("image_id") != image_id or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise ScanError("component evidence belongs to another image")
    prove_artifact(report, artifact)
    packages = []
    for result in report.get("Results") or []:
        if result.get("Class") != "lang-pkgs" or result.get("Type") != "node-pkg":
            raise ScanError("unsupported component scanner result")
        items = result.get("Packages")
        if not isinstance(items, list) or not items:
            raise ScanError("missing npm component coverage")
        for package in items:
            if not isinstance(package, dict) or (package.get("Name"), package.get("Version")) != (
                "wavesurfer.js",
                version,
            ):
                raise ScanError("scanner component identity differs from the inventory")
        packages.extend(items)
        vulnerabilities = result.get("Vulnerabilities")
        if vulnerabilities is not None:
            if not isinstance(vulnerabilities, list):
                raise ScanError("malformed component vulnerabilities")
            for finding in vulnerabilities:
                if (
                    not isinstance(finding, dict)
                    or finding.get("PkgName") != "wavesurfer.js"
                    or finding.get("InstalledVersion") != version
                    or not isinstance(finding.get("VulnerabilityID"), str)
                    or not finding["VulnerabilityID"]
                    or finding.get("Severity") not in ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL")
                    or not isinstance(finding.get("FixedVersion", ""), str)
                ):
                    raise ScanError("malformed component vulnerability identity")
    if not packages:
        raise ScanError("missing npm component coverage")
    found = collect_findings(report, load_ignores(ignores))
    log("info", f"Covered wavesurfer.js@{version}: both build-recorded bundle hashes verified against {image_id}")
    log("info", verdict_line(found, True))
    log("warning", RESIDUAL)
    return 1 if found.blocking else 0


def main() -> int:
    print_header(SCRIPT, (__doc__ or "").splitlines()[0], __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", choices=("prepare", "evaluate"))
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ignorefile", type=Path, default=Path(".trivyignore"))
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.image_id, args.output)
            return 0
        record = read_json(args.output / "inventory.json")
        if read_json(args.output / "sbom.cdx.json") != sbom(record):
            raise ScanError("scanned SBOM differs from the byte inventory")
        code = evaluate(
            record,
            load_report(args.output / "trivy.json"),
            args.image_id,
            str(args.output / "sbom.cdx.json"),
            args.ignorefile,
        )
        status = f"WaveSurfer component gate: exit {code}\n{RESIDUAL}\n"
        (args.output / "status.txt").write_text(status, encoding="utf-8")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with Path(summary).open("a", encoding="utf-8") as handle:
                handle.write(f"### WaveSurfer component gate\n\n{status}\n")
        return code
    except (ScanError, OSError, ValueError, subprocess.SubprocessError) as exc:
        log("error", f"Component gate infrastructure failure: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
