#!/usr/bin/env python3
"""Bind a converted image SBOM to the checked image and its pushed platform digest."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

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


def checked_purl(value: object) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or re.search(r"\s|%(?![0-9a-fA-F]{2})", value):
        raise ScanError("malformed package PURL")
    parts = urlsplit(value)
    path, separator, version = parts.path.rpartition("@")
    package_type, slash, name = path.partition("/")
    if (
        parts.scheme != "pkg"
        or parts.netloc
        or not re.fullmatch(r"[a-z][a-z0-9.+-]*", package_type)
        or not slash
        or not separator
        or not version
        or any(not segment or unquote(segment) in (".", "..") for segment in name.split("/"))
        or re.search(r"[\x00-\x20\x7f]", unquote(value))
    ):
        raise ScanError("malformed package PURL")
    if parts.query:
        qualifiers = parts.query.split("&")
        keys = []
        for qualifier in qualifiers:
            key, equals, content = qualifier.partition("=")
            if not re.fullmatch(r"[a-z][a-z0-9._-]*", key) or not equals or not content:
                raise ScanError("malformed package PURL qualifiers")
            keys.append(key)
        if len(keys) != len(set(keys)):
            raise ScanError("duplicate package PURL qualifier")
    return value


def component_identity(component: dict) -> tuple[str, str, str]:
    name = component.get("name")
    group = component.get("group", "")
    version = component.get("version", "")
    if not isinstance(name, str) or not name.strip() or not all(isinstance(v, str) for v in (group, version)):
        raise ScanError("malformed SBOM component identity")
    return group, name, version


def package_identity(package: dict, purl: str | None) -> tuple[str, str, str]:
    name = package.get("Name")
    version = package.get("Version")
    release = package.get("Release", "")
    epoch = package.get("Epoch", 0)
    if (
        not isinstance(name, str)
        or not name.strip()
        or not isinstance(version, str)
        or not version.strip()
        or not isinstance(release, str)
        or type(epoch) is not int
        or epoch < 0
    ):
        raise ScanError("malformed scan package identity")
    # Trivy v0.70.0 pkg/scan/utils.FormatVersion preserves release and nonzero epoch.
    if release:
        version = f"{version}-{release}"
    if epoch:
        version = f"{epoch}:{version}"
    group = ""
    if purl:
        parts = urlsplit(purl)
        path, _, version = parts.path.rpartition("@")
        package_type, _, namespaced_name = path.partition("/")
        version = unquote(version)
        for qualifier in parts.query.split("&"):
            key, _, value = qualifier.partition("=")
            if key == "epoch" and value != "0":
                version = f"{unquote(value)}:{version}"
        if package_type in ("npm", "maven"):
            group, _, name = namespaced_name.rpartition("/")
            group, name = unquote(group), unquote(name)
    return group, name, version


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
    components = sbom["components"]
    if not isinstance(components, list) or not all(isinstance(p, dict) for p in components):
        raise ScanError("malformed SBOM components")
    represented = set()
    unqualified = set()
    represented_purls = set()
    for component in components:
        identity = component_identity(component)
        purl = checked_purl(component.get("purl"))
        represented.add(identity)
        if purl:
            represented_purls.add(purl)
        else:
            unqualified.add(identity)
    for result in report["Results"]:
        packages = result.get("Packages", [])
        if not isinstance(packages, list) or not all(isinstance(p, dict) for p in packages):
            raise ScanError("malformed scan packages")
        for package in packages:
            identifier = package.get("Identifier", {})
            if not isinstance(identifier, dict):
                raise ScanError("malformed scan package identifier")
            purl = checked_purl(identifier.get("PURL"))
            identity = package_identity(package, purl)
            # The encoder copies canonical PURLs; they retain npm/Maven namespaces and OS qualifiers.
            if purl:
                present = purl in represented_purls or identity in unqualified
            else:
                present = identity in represented
            if not present:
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
