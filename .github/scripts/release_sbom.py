#!/usr/bin/env python3
"""Bind a converted image SBOM to the checked image and its pushed platform digest."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from ci_output import REPO_URL, log, print_header, write_outputs
from trivy_report import ScanError, load_report, prove_artifact, prove_coverage

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def checked_digest(value: str) -> str:
    if not DIGEST.fullmatch(value):
        raise ScanError("invalid SHA-256 digest")
    return value


def prepare(report_path: Path, sbom_path: Path, image_id: str, platform: str) -> dict:
    checked_digest(image_id)
    report = load_report(report_path)
    prove_artifact(report, image_id)
    prove_coverage(report, ["os-pkgs", "lang-pkgs"], None)
    config = report.get("Metadata", {}).get("ImageConfig", {})
    if platform != f"{config.get('os')}/{config.get('architecture')}":
        raise ScanError("scanned image platform differs from the release matrix")
    if sbom_path.stat().st_size > 16 * 1024 * 1024:
        raise ScanError("SBOM exceeds the attestation action's 16 MiB limit")
    sbom = json.loads(sbom_path.read_text(encoding="utf-8"))
    if sbom.get("bomFormat") != "CycloneDX" or not sbom.get("components"):
        raise ScanError("empty or unsupported SBOM")
    represented = {(p.get("name"), p.get("version")) for p in sbom["components"]}
    expected = {(p["Name"], p["Version"]) for r in report["Results"] for p in r.get("Packages", [])}
    if not expected <= represented:
        raise ScanError("SBOM omits packages from the complete image scan")
    if not re.fullmatch(r"linux/(amd64|arm64)", platform):
        raise ScanError("unsupported platform")
    return {
        "image_id": image_id,
        "platform": platform,
        "sbom_sha256": hashlib.sha256(sbom_path.read_bytes()).hexdigest(),
    }


def verify(binding_path: Path, sbom_path: Path, platform: str) -> dict:
    binding = json.loads(binding_path.read_text(encoding="utf-8"))
    checked_digest(binding["image_id"])
    if binding["platform"] != platform:
        raise ScanError("SBOM platform differs from the release matrix")
    if binding["sbom_sha256"] != hashlib.sha256(sbom_path.read_bytes()).hexdigest():
        raise ScanError("SBOM bytes differ from the checked image evidence")
    return binding


def main() -> int:
    print_header(SCRIPT, (__doc__ or "").splitlines()[0], __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["prepare", "bind", "verify"])
    parser.add_argument("--sbom", type=Path, required=True)
    parser.add_argument("--binding", type=Path, required=True)
    parser.add_argument("--platform", required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--image-id")
    parser.add_argument("--digest-file", type=Path)
    args = parser.parse_args()
    try:
        if args.operation == "prepare":
            if args.report is None or args.image_id is None:
                raise ScanError("prepare requires the report and checked image ID")
            binding = prepare(args.report, args.sbom, args.image_id, args.platform)
        else:
            binding = verify(args.binding, args.sbom, args.platform)
            if args.digest_file is None:
                raise ScanError("bind and verify require the platform push digest")
            digest = checked_digest(args.digest_file.read_text(encoding="utf-8").strip())
            if args.operation == "verify":
                if binding.get("registry_digest") != digest:
                    raise ScanError("SBOM binding differs from the platform push digest")
                write_outputs({"platform_digest": digest})
                return 0
            if args.image_id != binding["image_id"]:
                raise ScanError("loaded image differs from the SBOM image ID")
            binding["registry_digest"] = digest
        args.binding.write_text(json.dumps(binding, sort_keys=True) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError, ScanError) as exc:
        log("error", f"SBOM evidence rejected: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
