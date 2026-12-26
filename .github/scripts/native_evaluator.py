"""Require complete native Go feed coverage before applying the shared vulnerability policy."""

from __future__ import annotations

import re
from pathlib import Path

from ci_output import log
from native_inventory import sbom
from trivy_report import ScanError, collect_findings, load_ignores, prove_artifact, verdict_line

RESIDUAL = "FFmpeg/FFprobe static libraries, Essentia/FFTW and Deno remain outside this native Go gate."


def evaluate(record: dict, report: dict, image_id: str, artifact: str, ignores: Path) -> int:
    sbom(record)
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id) or record.get("image_id") != image_id:
        raise ScanError("native evidence belongs to another image")
    if report.get("SchemaVersion") != 2 or report.get("ArtifactType") != "cyclonedx":
        raise ScanError("not a native CycloneDX scan report")
    prove_artifact(report, artifact)
    results = report.get("Results")
    if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
        raise ScanError("missing or malformed native Go feed result")
    result = results[0]
    if result.get("Class") != "lang-pkgs" or result.get("Type") != "gobinary":
        raise ScanError("unsupported native Go feed result class")
    expected = {(item["name"], item["version"]) for item in record["packages"]}
    actual = set()
    packages = result.get("Packages")
    if not isinstance(packages, list) or not packages:
        raise ScanError("missing native Go package coverage")
    for package in packages:
        if not isinstance(package, dict):
            raise ScanError("malformed native scanner package")
        name, version = package.get("Name"), package.get("Version")
        if not isinstance(name, str) or not isinstance(version, str) or (name, version) not in expected:
            raise ScanError("native scanner package differs from embedded inventory")
        if (name, version) in actual:
            raise ScanError("duplicate native scanner package")
        actual.add((name, version))
    if actual != expected:
        raise ScanError("native feed omits embedded package identities")
    findings = result.get("Vulnerabilities", [])
    if not isinstance(findings, list):
        raise ScanError("malformed native vulnerabilities")
    for finding in findings:
        if (
            not isinstance(finding, dict)
            or not isinstance(finding.get("PkgName"), str)
            or not isinstance(finding.get("InstalledVersion"), str)
            or (finding["PkgName"], finding["InstalledVersion"]) not in expected
            or not isinstance(finding.get("VulnerabilityID"), str)
            or not finding["VulnerabilityID"]
            or finding.get("Severity") not in ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL")
            or not isinstance(finding.get("FixedVersion", ""), str)
        ):
            raise ScanError("malformed native vulnerability identity")
    found = collect_findings(report, load_ignores(ignores))
    log("info", f"Covered librespeed-cli@{record['version']}: {len(expected)} embedded Go/feed identities; {image_id}")
    log("info", verdict_line(found, True))
    log("warning", RESIDUAL)
    return 1 if found.blocking else 0
