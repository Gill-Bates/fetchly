#!/usr/bin/env python3
"""Evaluate a Trivy JSON report once for the job summary and the release notes.

Usage: trivy_summary.py status REPORT      one line for the release notes, always exit 0
       trivy_summary.py summary REPORT ARCH  markdown for the job summary, exit 1 when UNKNOWN

A report that is missing, not JSON or not shaped like a Trivy report is UNKNOWN, never zero
findings. Trivy omits ``Results`` when nothing was found, so an absent key is a clean scan
only when the report header (SchemaVersion, ArtifactName) is present.
"""

import json
import sys
from pathlib import Path

SEVERITIES = ("CRITICAL", "HIGH")
LISTED_ROWS = 20


class ReportError(Exception):
    """The report cannot be trusted as a statement about the image."""


def load_findings(path):
    """Return the CRITICAL/HIGH vulnerabilities of a valid report; anything else raises."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as err:
        raise ReportError(f"report not readable: {err.strerror or err}") from err
    except ValueError as err:
        raise ReportError("report is not valid JSON") from err
    if not isinstance(data, dict):
        raise ReportError("report is not a JSON object")
    if not isinstance(data.get("SchemaVersion"), int) or not isinstance(data.get("ArtifactName"), str):
        raise ReportError("report lacks SchemaVersion/ArtifactName, so it is not a Trivy report")
    results = data.get("Results")
    if results is None:
        return []
    if not isinstance(results, list):
        raise ReportError("Results is not a list")
    findings = []
    for result in results:
        if not isinstance(result, dict):
            raise ReportError("a Results entry is not an object")
        vulns = result.get("Vulnerabilities")
        if vulns is None:
            continue
        if not isinstance(vulns, list):
            raise ReportError("Vulnerabilities is not a list")
        for vuln in vulns:
            if not isinstance(vuln, dict) or not isinstance(vuln.get("Severity"), str):
                raise ReportError("a vulnerability entry has no Severity")
            if vuln["Severity"] in SEVERITIES:
                findings.append(vuln)
    return findings


def count(findings, severity):
    return sum(1 for vuln in findings if vuln["Severity"] == severity)


def status_line(path):
    """One-line verdict used in the release notes."""
    try:
        findings = load_findings(path)
    except ReportError as err:
        return f"❓ UNKNOWN: {err}"
    critical, high = count(findings, "CRITICAL"), count(findings, "HIGH")
    if not findings:
        return "✅ No HIGH/CRITICAL vulnerabilities found"
    return f"⚠ {critical} CRITICAL, {high} HIGH vulnerabilities"


def summary_markdown(path, arch):
    """Job-summary block and the exit code that belongs to it."""
    lines = [f"### Trivy Scan Results ({arch})"]
    try:
        findings = load_findings(path)
    except ReportError as err:
        lines.append(f"❌ ERROR: no usable Trivy report ({err}); the scan result is UNKNOWN.")
        return "\n".join(lines), 1
    if not findings:
        lines.append("✅ No HIGH/CRITICAL vulnerabilities found")
        return "\n".join(lines), 0
    lines.append(f"⚠ {count(findings, 'CRITICAL')} CRITICAL, {count(findings, 'HIGH')} HIGH vulnerabilities")
    lines.append("```")
    for vuln in findings[:LISTED_ROWS]:
        fields = (vuln["Severity"], vuln.get("VulnerabilityID"), vuln.get("PkgName"), vuln.get("InstalledVersion"))
        lines.append("\t".join("" if field is None else str(field) for field in fields))
    lines.append("```")
    return "\n".join(lines), 0


def main(argv):
    if len(argv) == 3 and argv[1] == "status":
        sys.stdout.write(f"{status_line(argv[2])}\n")
        return 0
    if len(argv) == 4 and argv[1] == "summary":
        text, code = summary_markdown(argv[2], argv[3])
        sys.stdout.write(f"{text}\n")
        return code
    sys.stderr.write(__doc__ or "")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
