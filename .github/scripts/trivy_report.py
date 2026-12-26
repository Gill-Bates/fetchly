#!/usr/bin/env python3
#
# .github/scripts/trivy_report.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#

"""Validate a Trivy JSON report, prove its coverage and print the markdown verdict.

The report is the complete scan output. Blocking is derived here: a fixable CRITICAL or HIGH
vulnerability without an unexpired --ignorefile entry, or any CRITICAL/HIGH misconfiguration or secret.

Exit 0: valid report with coverage (findings are counted, not failed on).
Exit 1: blocking findings present and --fail-on-findings was not "false".
Exit 2: scanner failure, meaning no valid report, an unreadable ignore file or a missing scan target.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import tomllib
from collections.abc import Collection
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"

CLASSES = ("os-pkgs", "lang-pkgs", "config", "secret")
SCOPE_LINE = (
    "_Scope: complete report; fixable HIGH/CRITICAL without an unexpired `.trivyignore` "
    "entry block, unfixed ones are counted only._"
)
SOURCE_SCOPE_LINE = (
    "_Scope: complete report; HIGH/CRITICAL secrets and misconfigurations without an "
    "unexpired `.trivyignore` entry block._"
)
SEVERITIES = ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL")
VULN_CLASSES = ("os-pkgs", "lang-pkgs")
IGNORE_LINE_RE = re.compile(r"^(\S+)\s+exp:(\d{4}-\d{2}-\d{2})$")
# Trivy log lines that mean the scan gated on nothing or on stale rules.
FORBIDDEN_LOG_LINES = ("No enabled scanners found", "Falling back to embedded checks")
# Logged by Trivy (pkg/commands/artifact/run.go, v0.70.0) only when the secret scanner is on.
SCANNER_ENABLED_LINE = "Secret scanning is enabled"
FAILED_PREFIX = "❌ Scan evaluation failed: "


class ScanError(Exception):
    """The report cannot prove a complete scan; the run ends with exit code 2."""


def load_report(path: Path) -> dict[str, Any]:
    """Read the report and check it is a Trivy report with an integer SchemaVersion."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ScanError(f"report missing or unreadable ({exc.__class__.__name__})") from exc
    version = data.get("SchemaVersion") if isinstance(data, dict) else None
    if not isinstance(version, int) or isinstance(version, bool):
        raise ScanError("not a Trivy report (SchemaVersion is not an integer)")
    results = data.get("Results")
    if results is not None and not (isinstance(results, list) and all(isinstance(r, dict) for r in results)):
        raise ScanError("Results is not a list of objects")
    return data


def results_of(report: dict[str, Any]) -> list[dict[str, Any]]:
    return report.get("Results") or []


def input_is_present(path: Path) -> bool:
    """A scan input counts as present when it is a non-empty file or directory."""
    if path.is_dir():
        return any(path.iterdir())
    return path.is_file() and path.stat().st_size > 0


def prove_coverage(report: dict[str, Any], classes: list[str], scan_input: Path | None) -> list[str]:
    """Return one line per covered target; raise ScanError for the first missing proof."""
    covered: list[str] = []
    for cls in dict.fromkeys(classes):
        if cls == "secret":
            # A clean secret scan has no Results, so only the input can prove coverage.
            if scan_input is None or not input_is_present(scan_input):
                raise ScanError("secret scan input missing or empty")
            covered.append(f"secret: input {scan_input} is present")
            continue
        field = "MisconfSummary" if cls == "config" else "Packages"
        proofs = [
            r
            for r in results_of(report)
            if r.get("Class") == cls
            and (isinstance(r.get(field), dict) if cls == "config" else isinstance(r.get(field), list) and r[field])
        ]
        if not proofs:
            hint = "" if cls == "config" else " (scan without list-all-pkgs?)"
            raise ScanError(f"no {cls} result with {field} in the report{hint}")
        for r in proofs:
            size = "" if cls == "config" else f", {len(r[field])} packages"
            covered.append(f"{cls}: {r.get('Target', 'unknown target')}{size}")
    return covered


def prove_targets(report: dict[str, Any], targets: list[str], cls: str | None = None) -> list[str]:
    """Each named target must be a result that lists packages, so a clean file counts."""
    covered: list[str] = []
    for target in dict.fromkeys(targets):
        hits = [
            r
            for r in results_of(report)
            if r.get("Target") == target
            and (cls is None or r.get("Class") == cls)
            and isinstance(r.get("Packages"), list)
            and r["Packages"]
        ]
        if not hits:
            raise ScanError(f"scan target {target} has no result with packages")
        covered.append(f"target: {target}, {len(hits[0]['Packages'])} packages")
    return covered


def frozen_packages(path: Path) -> tuple[set[tuple[str, str]], list[str]]:
    """Read exact frozen identities; report recognized non-pin requirements as unscanned."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError) as exc:
        raise ScanError(f"frozen input missing or unreadable ({exc.__class__.__name__})") from exc
    packages: set[tuple[str, str]] = set()
    unsupported: list[str] = []
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(
            r"([A-Za-z0-9][A-Za-z0-9._-]*)=="
            r"((?:[0-9]+!)?[0-9]+(?:\.[0-9]+)*(?:[a-z]+[0-9]+)?"
            r"(?:\.(?:post|dev)[0-9]+)*(?:\+[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*)?)",
            line,
            re.IGNORECASE,
        )
        if match:
            packages.add((re.sub(r"[-_.]+", "-", match[1]).lower(), match[2]))
        elif re.match(r"(?:-e\s+|[A-Za-z0-9][A-Za-z0-9._-]*\s*@\s+|https?://|git\+|\.{1,2}/|/)", line) or re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[A-Za-z0-9,._-]+\])?(?:[<>!~]=?|===)[0-9][A-Za-z0-9.,!+_<>~= -]*",
            line,
        ):
            unsupported.append(f"{path.name}:{number}: {line}")
        else:
            raise ScanError(f"{path.name}:{number}: malformed frozen requirement")
    if not packages:
        raise ScanError("frozen input contains no exact package identities")
    return packages, unsupported


def prove_frozen_input(report: dict[str, Any], path: Path, target: str) -> list[str]:
    expected, unsupported = frozen_packages(path)
    prove_targets(report, [target], "lang-pkgs")
    actual: set[tuple[str, str]] = set()
    for result in results_of(report):
        if result.get("Target") != target or result.get("Class") != "lang-pkgs":
            continue
        if not isinstance(result.get("Packages"), list):
            raise ScanError(f"scan target {target} has a malformed package list")
        for package in result["Packages"]:
            if not isinstance(package, dict):
                raise ScanError(f"scan target {target} has a malformed package identity")
            name, version = package.get("Name"), package.get("Version")
            if not isinstance(name, str) or not isinstance(version, str) or not name or not version:
                raise ScanError(f"scan target {target} has an incomplete package identity")
            actual.add((re.sub(r"[-_.]+", "-", name).lower(), version))
    missing = expected - actual
    if missing:
        identities = ", ".join(f"{name}=={version}" for name, version in sorted(missing))
        raise ScanError(f"scan target {target} is missing frozen identities: {identities}")
    log("info", f"Covered frozen input: {len(expected)} exact package identities")
    return unsupported


def prove_artifact(report: dict[str, Any], expected: str) -> str:
    """The report must name the scanned reference, so it cannot be one of another image."""
    actual = report.get("ArtifactName")
    if actual != expected:
        raise ScanError(f"report is for {actual!r}, expected {expected!r}")
    return f"artifact: {actual}"


def prove_lock_input(report: dict[str, Any], path: Path, target: str) -> list[str]:
    """Require every registry identity, including dev packages, in the lockfile's result."""
    try:
        with path.open("rb") as handle:
            packages = tomllib.load(handle).get("package")
    except (OSError, ValueError) as exc:
        raise ScanError(f"lock input missing or unreadable ({exc.__class__.__name__})") from exc
    if not isinstance(packages, list) or not packages:
        raise ScanError("lock input contains no package records")
    prove_targets(report, [target], "lang-pkgs")
    actual: set[tuple[str, str]] = set()
    for result in results_of(report):
        if result.get("Target") != target or result.get("Class") != "lang-pkgs":
            continue
        for package in result.get("Packages", []):
            if not isinstance(package, dict):
                raise ScanError("lock scan has a malformed package identity")
            name, version = package.get("Name"), package.get("Version")
            if not isinstance(name, str) or not isinstance(version, str) or not name or not version:
                raise ScanError("lock scan has an incomplete package identity")
            actual.add((re.sub(r"[-_.]+", "-", name).lower(), version))
    expected: set[tuple[str, str]] = set()
    unsupported: list[str] = []
    for package in packages:
        if not isinstance(package, dict) or not isinstance(package.get("source"), dict):
            raise ScanError("lock input has a malformed package record")
        source = package["source"]
        if "virtual" in source:
            continue
        name, version = package.get("name"), package.get("version")
        if not isinstance(name, str) or not isinstance(version, str) or not name or not version:
            raise ScanError("lock input has an incomplete package identity")
        identity = (re.sub(r"[-_.]+", "-", name).lower(), version)
        if "registry" in source:
            expected.add(identity)
        elif identity not in actual:
            unsupported.append(f"{identity[0]}=={version}: non-registry source absent from scanner package results")
    if not expected:
        raise ScanError("lock input contains no registry package identities")
    missing = expected - actual
    if missing:
        identities = ", ".join(f"{name}=={version}" for name, version in sorted(missing))
        raise ScanError(f"scan target {target} is missing locked identities: {identities}")
    log("info", f"Covered lock input: {len(expected)} registry identities, including development dependencies")
    return unsupported


def check_scanner_log(path: Path, required: tuple[str, ...] = ()) -> None:
    """Fail on a scan on nothing or on embedded rules, or on a missing required line."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise ScanError(f"scanner log missing or unreadable ({exc.__class__.__name__})") from exc
    for marker in FORBIDDEN_LOG_LINES:
        if any(marker.lower() in line.lower() for line in lines):
            raise ScanError(f"scanner log contains '{marker}'")
    for marker in required:
        if not any(marker.lower() in line.lower() for line in lines):
            raise ScanError(f"scanner log lacks '{marker}'")


def _clean(value: Any) -> str:
    """Make a report value safe for a markdown code block."""
    return re.sub(r"[`\r\n\t]+", " ", str(value))


def today() -> date:
    return datetime.now(UTC).date()


def load_ignores(path: Path) -> frozenset[str]:
    """Return the IDs of unexpired entries of a plain .trivyignore; any other line fails.

    Every entry needs `exp:YYYY-MM-DD`; the entry stops applying on that date.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError) as exc:
        raise ScanError(f"ignore file missing or unreadable ({exc.__class__.__name__})") from exc
    ids: set[str] = set()
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = IGNORE_LINE_RE.match(line)
        if match is None:
            raise ScanError(f"{path.name}:{number} is not '<ID> exp:YYYY-MM-DD'")
        try:
            expires = date.fromisoformat(match[2])
        except ValueError as exc:
            raise ScanError(f"{path.name}:{number} has an invalid date") from exc
        if today() < expires:
            ids.add(match[1])
        else:
            log("warning", f"{path.name}:{number} {match[1]} expired on {expires}")
    return frozenset(ids)


class Findings:
    """Rows are (severity, id, subject, detail); blocking ones decide the verdict."""

    def __init__(self) -> None:
        self.blocking: list[tuple[str, str, str, str]] = []
        self.unfixed = {"CRITICAL": 0, "HIGH": 0}
        self.ignored = 0

    def add_unless_ignored(self, severity: str, ident: str, target: str, ignores: Collection[str]) -> None:
        if severity not in ("CRITICAL", "HIGH"):
            return
        if ident in ignores:
            self.ignored += 1
        else:
            self.blocking.append((severity, ident, target, ""))

    def count(self, severity: str) -> int:
        return sum(1 for row in self.blocking if row[0] == severity)


def _entry(item: Any, id_key: str) -> dict[str, Any]:
    """Return a finding entry that names an ID and a known severity, else fail the scan."""
    if not isinstance(item, dict) or item.get("Severity") not in SEVERITIES or not item.get(id_key):
        raise ScanError("report holds an incomplete finding entry")
    return item


def collect_findings(report: dict[str, Any], ignores: Collection[str] = frozenset()) -> Findings:
    """Split the findings of a complete report into blocking, unfixed and ignored."""
    found = Findings()
    for r in results_of(report):
        target = r.get("Target", "")
        for item in r.get("Vulnerabilities") or []:
            v = _entry(item, "VulnerabilityID")
            if not v.get("PkgName"):
                raise ScanError("report holds an incomplete finding entry")
            severity = v["Severity"]
            if severity not in ("CRITICAL", "HIGH"):
                continue
            if not v.get("FixedVersion"):
                found.unfixed[severity] += 1
            elif v["VulnerabilityID"] in ignores:
                found.ignored += 1
            else:
                detail = f"{v.get('InstalledVersion', '')} -> {v['FixedVersion']}"
                found.blocking.append((severity, v["VulnerabilityID"], v["PkgName"], detail))
        for item in r.get("Misconfigurations") or []:
            m = _entry(item, "ID")
            if m.get("Status", "FAIL") == "FAIL":
                found.add_unless_ignored(m["Severity"], m["ID"], target, ignores)
        for item in r.get("Secrets") or []:
            sec = _entry(item, "RuleID")
            found.add_unless_ignored(sec["Severity"], sec["RuleID"], target, ignores)
    return found


def verdict_line(found: Findings, vuln_scan: bool) -> str:
    critical, high = found.count("CRITICAL"), found.count("HIGH")
    if critical + high > 0:
        line = f"⚠️ {critical} CRITICAL, {high} HIGH with a fix available"
    else:
        line = "✅ No HIGH/CRITICAL findings with a fix available"
    if not vuln_scan:
        return f"{line.replace(' with a fix available', '')} (ignored: {found.ignored})"
    return (
        f"{line} (unfixed, not blocking: {found.unfixed['CRITICAL']} CRITICAL, "
        f"{found.unfixed['HIGH']} HIGH; ignored: {found.ignored})"
    )


def render(
    title: str | None,
    verdict: str,
    rows: list[tuple[str, ...]],
    limit: int,
    scope: str = SCOPE_LINE,
) -> str:
    """Build stdout: the bare verdict line, or the full summary block with a title."""
    if title is None:
        return verdict
    lines = [f"### {_clean(title)}", verdict]
    if verdict.startswith(FAILED_PREFIX):
        return "\n".join(lines)
    lines += ["", scope]
    if rows and limit > 0:
        lines.append("```")
        lines.extend("\t".join(_clean(c) for c in row) for row in rows[:limit])
        lines.append("```")
    return "\n".join(lines)


def write_verdict(path: Path | None, verdict: str) -> None:
    if path is None:
        return
    try:
        path.write_text(f"{verdict}\n", encoding="utf-8")
    except OSError as exc:
        raise ScanError(f"cannot write verdict file ({exc.__class__.__name__})") from exc


def run_status(args: argparse.Namespace) -> int:
    report = load_report(args.report)
    # A clean secret scan has no Results, so the log must show the scanner was enabled.
    required = (SCANNER_ENABLED_LINE,) if "secret" in args.expect_class else ()
    if required and args.log_file is None:
        raise ScanError("secret scan needs --log-file to prove the scanner ran")
    if args.log_file is not None:
        check_scanner_log(args.log_file, required)
    covered = prove_coverage(report, args.expect_class, args.input)
    for cls, target in args.expect_class_target:
        if cls not in VULN_CLASSES:
            raise ScanError("class-target coverage requires os-pkgs or lang-pkgs")
        covered.extend(prove_targets(report, [target], cls))
    unsupported: list[str] = []
    if args.frozen_input is not None:
        if len(args.expect_target) != 1:
            raise ScanError("--frozen-input requires exactly one --expect-target")
        unsupported = prove_frozen_input(report, args.frozen_input, args.expect_target[0])
        for line in unsupported:
            log("warning", f"Not scanned: {line}")
    if args.lock_input is not None:
        if args.frozen_input is not None or len(args.expect_target) != 1:
            raise ScanError("--lock-input requires exactly one --expect-target and no --frozen-input")
        unsupported = prove_lock_input(report, args.lock_input, args.expect_target[0])
        for line in unsupported:
            log("warning", f"Not scanned: {line}")
    if args.expect_artifact:
        covered.append(prove_artifact(report, args.expect_artifact))
    for line in [*covered, *prove_targets(report, args.expect_target)]:
        log("info", f"Covered {line}")
    ignores = load_ignores(args.ignorefile) if args.ignorefile else frozenset()
    found = collect_findings(report, ignores)
    vuln_scan = any(cls in VULN_CLASSES for cls in args.expect_class)
    verdict = verdict_line(found, vuln_scan)
    write_verdict(args.verdict_file, verdict)
    scope = SCOPE_LINE if vuln_scan else SOURCE_SCOPE_LINE
    if args.lock_input is not None:
        scope += (
            "\n\nLockfile coverage proves package identities, not native library or metadata-free binary coverage. "
            "The release image scan owns installed OS/language packages; embedded native libraries remain "
            "unproven where their metadata is absent."
        )
    if unsupported:
        scope += "\n\nNot scanned (unsupported input records):\n" + "\n".join(
            f"- `{_clean(line)}`" for line in unsupported
        )
    sys.stdout.write(render(args.summary_title, verdict, found.blocking, args.list, scope) + "\n")
    if found.blocking and args.fail_on_findings == "true":
        log("error", verdict)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(__doc__ or "").strip().splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    status = sub.add_parser("status", help="Evaluate one report.")
    status.add_argument("report", type=Path, help="Trivy JSON report")
    status.add_argument(
        "--expect-class",
        action="append",
        choices=CLASSES,
        required=True,
        help="Result class the scan must cover; repeat for several",
    )
    status.add_argument(
        "--expect-target",
        action="append",
        default=[],
        help="Result target that must list packages; repeat for several",
    )
    status.add_argument(
        "--expect-class-target",
        action="append",
        nargs=2,
        default=[],
        metavar=("CLASS", "TARGET"),
        help="Package target that must appear in the specified class; repeat for several",
    )
    status.add_argument("--frozen-input", type=Path, help="Compare every frozen name==version to --expect-target")
    status.add_argument("--lock-input", type=Path, help="Compare every locked registry identity to --expect-target")
    status.add_argument(
        "--expect-artifact",
        help="Reference the scan must name as ArtifactName (an image ID or digest reference)",
    )
    status.add_argument("--log-file", type=Path, help="Captured scanner log; required for class secret")
    status.add_argument("--input", type=Path, help="Scan input, required for 'secret'")
    status.add_argument(
        "--fail-on-findings",
        nargs="?",
        const="true",
        default="false",
        choices=("true", "false"),
        help="Exit 1 on blocking findings; a value lets a workflow pass its gate switch",
    )
    status.add_argument("--ignorefile", type=Path, help="Plain .trivyignore applied to the verdict only")
    status.add_argument("--verdict-file", type=Path, help="Also write the verdict line here")
    status.add_argument("--summary-title", help="Print a markdown summary under this heading")
    status.add_argument("--list", type=int, default=0, help="List up to N findings")
    return parser


def main(argv: list[str] | None = None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(line_buffering=True, encoding="utf-8")
    print_header(SCRIPT, (__doc__ or "").strip().splitlines()[0], __author__, HELP_URL)
    args = build_parser().parse_args(argv)
    try:
        return run_status(args)
    except ScanError as exc:
        verdict = f"{FAILED_PREFIX}{exc}"
        log("error", verdict)
        try:
            write_verdict(args.verdict_file, verdict)
        except ScanError as write_exc:
            log("error", str(write_exc))
        sys.stdout.write(render(args.summary_title, verdict, [], 0) + "\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
