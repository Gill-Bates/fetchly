#!/usr/bin/env python3
#
# tests/test_trivy_report.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Report validation, coverage proof and verdict of .github/scripts/trivy_report.py."""

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import ci_dependency_scan
import ci_gate
import ci_output
import pytest
import source_scan
import trivy_report as tr


def os_result(vulns=()):
    result = {
        "Target": "img (debian 13.7)",
        "Class": "os-pkgs",
        "Type": "debian",
        "Packages": [{"Name": "libc6", "Version": "2.41"}],
    }
    if vulns:
        result["Vulnerabilities"] = list(vulns)
    return result


def lang_result(vulns=()):
    result = {
        "Target": "Python",
        "Class": "lang-pkgs",
        "Type": "python-pkg",
        "Packages": [{"Name": "requests", "Version": "2.32.0"}],
    }
    if vulns:
        result["Vulnerabilities"] = list(vulns)
    return result


def vuln(severity="HIGH", vid="CVE-2026-0001", pkg="libc6", version="2.41", fixed="2.42"):
    entry = {
        "VulnerabilityID": vid,
        "PkgName": pkg,
        "InstalledVersion": version,
        "Severity": severity,
    }
    if fixed:
        entry["FixedVersion"] = fixed
    return entry


def write(tmp_path, results=None, **top):
    report = {"SchemaVersion": 2, "ArtifactType": "container_image", **top}
    if results is not None:
        report["Results"] = results
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


def run(path, *extra, classes=("os-pkgs", "lang-pkgs")):
    argv = ["status", str(path)]
    for cls in classes:
        argv += ["--expect-class", cls]
    return tr.main([*argv, *extra])


def test_clean_image_report(tmp_path, capsys):
    path = write(tmp_path, [os_result(), lang_result()])
    assert run(path) == 0
    captured = capsys.readouterr()
    assert (
        captured.out
        == "✅ No HIGH/CRITICAL findings with a fix available (unfixed, not blocking: 0 CRITICAL, 0 HIGH; ignored: 0)\n"
    )
    assert captured.err.splitlines()[0] == "Script: trivy_report.py"
    assert "Covered os-pkgs: img (debian 13.7), 1 packages" in captured.err


def test_findings_are_counted_but_do_not_fail_by_default(tmp_path, capsys):
    path = write(
        tmp_path,
        [
            os_result([vuln("CRITICAL"), vuln("HIGH"), vuln("MEDIUM")]),
            lang_result([vuln("HIGH", "CVE-2026-0002", "requests")]),
        ],
    )
    assert run(path) == 0
    assert capsys.readouterr().out.startswith("⚠️ 1 CRITICAL, 2 HIGH with a fix available (")
    assert run(path, "--fail-on-findings") == 1


def test_verdict_file_and_summary_block(tmp_path, capsys):
    path = write(tmp_path, [os_result([vuln()]), lang_result()])
    verdict = tmp_path / "x.status"
    assert (
        run(
            path,
            "--verdict-file",
            str(verdict),
            "--summary-title",
            "Trivy (amd64)",
            "--list",
            "5",
        )
        == 0
    )
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "### Trivy (amd64)"
    assert out[1].startswith("⚠️ 0 CRITICAL, 1 HIGH with a fix available (")
    assert "```" in out
    assert "HIGH\tCVE-2026-0001\tlibc6\t2.41 -> 2.42" in out
    assert verdict.read_text(encoding="utf-8") == out[1] + "\n"


def test_listing_is_capped(tmp_path, capsys):
    vulns = [vuln(vid=f"CVE-2026-{i:04d}") for i in range(10)]
    path = write(tmp_path, [os_result(vulns), lang_result()])
    run(path, "--summary-title", "t", "--list", "3")
    assert sum(1 for ln in capsys.readouterr().out.splitlines() if ln.startswith("HIGH\t")) == 3


def test_missing_report_is_scanner_failure(tmp_path, capsys):
    verdict = tmp_path / "x.status"
    assert (
        run(
            tmp_path / "nope.json",
            "--verdict-file",
            str(verdict),
            "--summary-title",
            "T",
        )
        == 2
    )
    captured = capsys.readouterr()
    assert captured.out == "### T\n❌ Scan evaluation failed: report missing or unreadable (FileNotFoundError)\n"
    assert verdict.read_text(encoding="utf-8").startswith("❌ Scan evaluation failed")


@pytest.mark.parametrize("schema", ["2", None, True, 2.5])
def test_schema_version_must_be_integer(tmp_path, schema):
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"SchemaVersion": schema, "Results": []}), encoding="utf-8")
    assert run(path) == 2


def test_non_object_and_invalid_json_fail(tmp_path):
    path = tmp_path / "r.json"
    path.write_text("[]", encoding="utf-8")
    assert run(path) == 2
    path.write_text("{not json", encoding="utf-8")
    assert run(path) == 2


def test_empty_report_has_no_coverage(tmp_path):
    assert run(write(tmp_path)) == 2
    assert run(write(tmp_path, [])) == 2


def test_listed_target_without_packages_is_no_proof(tmp_path, capsys):
    bare = {"Target": "Python", "Class": "lang-pkgs", "Vulnerabilities": [vuln()]}
    assert run(write(tmp_path, [os_result(), bare])) == 2
    assert "list-all-pkgs" in capsys.readouterr().err


def test_missing_expected_class_fails(tmp_path):
    assert run(write(tmp_path, [os_result()])) == 2
    assert run(write(tmp_path, [os_result()]), classes=("os-pkgs",)) == 0


def test_results_must_be_list_of_objects(tmp_path):
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"SchemaVersion": 2, "Results": {"a": 1}}), encoding="utf-8")
    assert run(path) == 2


def config_result(failures=0, items=()):
    result = {
        "Target": "docker/Dockerfile",
        "Class": "config",
        "Type": "dockerfile",
        "MisconfSummary": {"Successes": 20, "Failures": failures},
    }
    if items:
        result["Misconfigurations"] = list(items)
    return result


def test_config_clean_scan_is_proven_by_summary(tmp_path, capsys):
    path = write(tmp_path, [config_result()], ArtifactType="repository")
    assert run(path, classes=("config",)) == 0
    assert "Covered config: docker/Dockerfile" in capsys.readouterr().err


def test_config_failures_count_and_passes_do_not(tmp_path, capsys):
    items = [
        {"ID": "DS-0002", "Severity": "HIGH", "Status": "FAIL"},
        {"ID": "DS-0026", "Severity": "HIGH", "Status": "PASS"},
        {"ID": "DS-0001", "Severity": "LOW", "Status": "FAIL"},
    ]
    path = write(tmp_path, [config_result(1, items)])
    assert run(path, classes=("config",)) == 0
    assert capsys.readouterr().out == "⚠️ 0 CRITICAL, 1 HIGH (ignored: 0)\n"


def test_config_without_summary_fails(tmp_path):
    path = write(tmp_path, [{"Target": "x", "Class": "config"}])
    assert run(path, classes=("config",)) == 2


def test_secret_scan_needs_input_proof_not_results(tmp_path, capsys):
    path = write(tmp_path, ArtifactType="repository")
    scan_dir = tmp_path / "src"
    scan_dir.mkdir()
    assert run(path, classes=("secret",)) == 2
    assert run(path, "--input", str(scan_dir), classes=("secret",)) == 2
    (scan_dir / "a.txt").write_text("x", encoding="utf-8")
    log_file = tmp_path / "trivy.log"
    log_file.write_text("INFO [secret] Secret scanning is enabled\n", encoding="utf-8")
    capsys.readouterr()
    args = ("--input", str(scan_dir), "--log-file", str(log_file))
    assert run(path, *args, classes=("secret",)) == 0
    assert capsys.readouterr().out.startswith("✅")


def test_secret_scan_without_proof_of_the_scanner_fails(tmp_path):
    path = write(tmp_path, [], ArtifactType="filesystem")
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    scan = ("--input", str(tmp_path))
    # No log at all, and a log without the enabled line, both prove nothing.
    assert run(path, *scan, classes=("secret",)) == 2
    log_file = tmp_path / "trivy.log"
    log_file.write_text("INFO [misconfig] scanning\n", encoding="utf-8")
    assert run(path, *scan, "--log-file", str(log_file), classes=("secret",)) == 2


def test_secret_findings_are_counted(tmp_path, capsys):
    secret = {
        "Target": "a.env",
        "Class": "secret",
        "Secrets": [{"RuleID": "aws", "Severity": "CRITICAL"}],
    }
    path = write(tmp_path, [secret])
    target = tmp_path / "f.txt"
    target.write_text("x", encoding="utf-8")
    log_file = tmp_path / "trivy.log"
    log_file.write_text("INFO [secret] Secret scanning is enabled\n", encoding="utf-8")
    argv = ("--input", str(target), "--log-file", str(log_file), "--fail-on-findings")
    assert run(path, *argv, classes=("secret",)) == 1
    assert capsys.readouterr().out.startswith("⚠️ 1 CRITICAL, 0 HIGH")


def test_summary_block_values_cannot_close_the_code_fence(tmp_path, capsys):
    path = write(tmp_path, [os_result([vuln(pkg="a```\n## x")]), lang_result()])
    run(path, "--summary-title", "t", "--list", "5")
    assert capsys.readouterr().out.count("```") == 2


def test_expect_class_is_required(tmp_path):
    with pytest.raises(SystemExit) as exc:
        tr.main(["status", str(write(tmp_path, [os_result()]))])
    assert exc.value.code == 2


def frozen_result(packages=1):
    return {
        "Target": "requirements.txt",
        "Class": "lang-pkgs",
        "Type": "pip",
        "Packages": [{"Name": "jinja2", "Version": "3.1.6"}] * packages,
    }


def test_expected_target_with_packages_is_proven(tmp_path, capsys):
    path = write(tmp_path, [frozen_result()])
    assert run(path, "--expect-target", "requirements.txt", classes=("lang-pkgs",)) == 0
    assert capsys.readouterr().out.startswith("✅")


@pytest.mark.parametrize(
    "results",
    [
        [lang_result()],
        [frozen_result(packages=0)],
        [{**frozen_result(), "Target": "docs/requirements.txt"}],
    ],
)
def test_expected_target_missing_or_empty_fails(tmp_path, results):
    path = write(tmp_path, results)
    assert run(path, "--expect-target", "requirements.txt", classes=("lang-pkgs",)) == 2


@pytest.mark.parametrize(
    "packages, expected",
    [
        ([{"Name": "Jinja2", "Version": "3.1.6"}, {"Name": "My_Package", "Version": "1.0"}], 0),
        ([{"Name": "jinja2", "Version": "3.1.5"}, {"Name": "my-package", "Version": "1.0"}], 2),
        ([{"Name": "jinja2", "Version": "3.1.6"}], 2),
    ],
)
def test_frozen_input_requires_every_normalized_name_and_version(tmp_path, packages, expected):
    frozen = tmp_path / "requirements.txt"
    frozen.write_text("Jinja2==3.1.6\nmy.package==1.0\n", encoding="utf-8")
    path = write(tmp_path, [{**frozen_result(), "Packages": packages}])
    assert (
        run(path, "--expect-target", "requirements.txt", "--frozen-input", str(frozen), classes=("lang-pkgs",))
        == expected
    )


@pytest.mark.parametrize("text", ["", "# only comments\n", "jinja2==\n", "jinja2=>3\n", "jinja2==1..2\n", "garbage\n"])
def test_empty_or_malformed_frozen_input_fails(tmp_path, text):
    frozen = tmp_path / "requirements.txt"
    frozen.write_text(text, encoding="utf-8")
    assert (
        run(
            write(tmp_path, [frozen_result()]),
            "--expect-target",
            "requirements.txt",
            "--frozen-input",
            str(frozen),
            classes=("lang-pkgs",),
        )
        == 2
    )


def test_unsupported_frozen_references_are_reported_as_not_scanned(tmp_path, capsys):
    frozen = tmp_path / "requirements.txt"
    frozen.write_text("jinja2==3.1.6\n-e ./local\nother @ https://example.invalid/other.whl\n", encoding="utf-8")
    assert (
        run(
            write(tmp_path, [frozen_result()]),
            "--expect-target",
            "requirements.txt",
            "--frozen-input",
            str(frozen),
            "--summary-title",
            "Docs",
            classes=("lang-pkgs",),
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "Not scanned" in captured.out and "-e ./local" in captured.out
    assert "Not scanned" in captured.err


def test_frozen_input_missing_target_and_wrong_class_fail(tmp_path):
    frozen = tmp_path / "requirements.txt"
    frozen.write_text("jinja2==3.1.6\n", encoding="utf-8")
    path = write(tmp_path, [lang_result(), {**frozen_result(), "Class": "os-pkgs"}])
    assert run(path, "--expect-target", "requirements.txt", "--frozen-input", str(frozen), classes=("lang-pkgs",)) == 2
    assert run(path, "--expect-class-target", "lang-pkgs", "requirements.txt", classes=("lang-pkgs",)) == 2


@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped", None])
def test_required_ci_rejects_missing_or_unsuccessful_python_coverage(result):
    results = {name: {"result": "success"} for name in ci_gate.REQUIRED_JOBS}
    assert ci_gate.aggregate(json.dumps(results)) == []
    results["python"]["result"] = result
    assert ci_gate.aggregate(json.dumps(results)) == ["python"]
    del results["python"]
    with pytest.raises(ValueError, match="complete required job set"):
        ci_gate.aggregate(json.dumps(results))


@pytest.mark.parametrize("raw", ["", "{}", "[]", "null", "{not-json"])
def test_required_ci_rejects_empty_or_malformed_results(raw):
    with pytest.raises(ValueError):
        ci_gate.aggregate(raw)


def test_required_ci_workflow_names_every_required_job_and_runs_after_skips():
    import yaml

    root = Path(__file__).resolve().parents[1]
    jobs = yaml.safe_load((root / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    gate = jobs["required"]
    assert gate["if"] == "always()"
    assert set(gate["needs"]) == {*ci_gate.REQUIRED_JOBS, "admission"} == set(jobs) - {"required"}
    assert gate["steps"][-1]["run"] == "python3 .github/scripts/ci-admission.py aggregate"
    assert gate["steps"][-1]["env"]["CI_RESULTS"] == "${{ toJSON(needs) }}"
    wheels = yaml.safe_load((root / ".github/workflows/wheels.yml").read_text(encoding="utf-8"))
    assert wheels["jobs"]["preflight"]["steps"][-1]["run"] == "uv lock --check"
    assert wheels["jobs"]["wheels"]["needs"] == "preflight"
    docs = yaml.safe_load((root / ".github/workflows/docs-build.yml").read_text(encoding="utf-8"))
    assert docs["jobs"]["deploy"]["permissions"]["contents"] == "read"
    assert docs["jobs"]["deploy"]["concurrency"] == {"group": "pages", "cancel-in-progress": False}
    evaluate = next(step for step in docs["jobs"]["security-scan"]["steps"] if step["name"] == "Evaluate Trivy report")
    assert '--frozen-input "$RUNNER_TEMP/docs-scan/requirements.txt"' in evaluate["run"]


@pytest.mark.parametrize("version, valid", [("1.2.3", True), ("1.2.3-rc.1", True), ("1.2", False), ("1.2.3.4", False)])
def test_manifest_admission_shares_release_version_rule(tmp_path, version, valid):
    (tmp_path / "pyproject.toml").write_text(f'[project]\nversion="{version}"\n', encoding="utf-8")
    if valid:
        ci_gate.manifest(tmp_path)
    else:
        with pytest.raises(ValueError, match="three components"):
            ci_gate.manifest(tmp_path)


@pytest.mark.parametrize(
    "line",
    [
        "WARN No enabled scanners found",
        "WARN [misconfig] Falling back to embedded checks",
        "warn: falling back to embedded checks",
    ],
)
def test_bad_scanner_log_lines_fail_the_scan(tmp_path, line):
    log_file = tmp_path / "trivy.log"
    log_file.write_text(f"INFO ok\n{line}\n", encoding="utf-8")
    path = write(tmp_path, [config_result()])
    assert run(path, "--log-file", str(log_file), classes=("config",)) == 2


def test_clean_scanner_log_passes_and_missing_log_fails(tmp_path):
    log_file = tmp_path / "trivy.log"
    log_file.write_text("INFO [misconfig] scanning is enabled\n", encoding="utf-8")
    path = write(tmp_path, [config_result()])
    assert run(path, "--log-file", str(log_file), classes=("config",)) == 0
    assert run(path, "--log-file", str(tmp_path / "gone.log"), classes=("config",)) == 2


def test_failing_on_findings_logs_the_verdict_as_error(tmp_path, capsys):
    path = write(tmp_path, [os_result([vuln()]), lang_result()])
    assert run(path, "--fail-on-findings") == 1
    assert "1 HIGH" in capsys.readouterr().err


def test_unfixed_findings_are_counted_and_never_block(tmp_path, capsys):
    path = write(tmp_path, [os_result([vuln("CRITICAL", fixed=""), vuln("HIGH", fixed="")]), lang_result()])
    assert run(path, "--fail-on-findings") == 0
    assert "unfixed, not blocking: 1 CRITICAL, 1 HIGH; ignored: 0" in capsys.readouterr().out


def test_gate_switch_value_decides_whether_findings_fail(tmp_path):
    path = write(tmp_path, [os_result([vuln()]), lang_result()])
    assert run(path, "--fail-on-findings", "false") == 0
    assert run(path, "--fail-on-findings", "true") == 1


def ignore_file(tmp_path, text):
    path = tmp_path / ".trivyignore"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_unexpired_ignore_entry_is_applied_and_counted(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(tr, "today", lambda: tr.date(2026, 6, 1))
    path = write(tmp_path, [os_result([vuln()]), lang_result()])
    ignores = ignore_file(tmp_path, "# reason\nCVE-2026-0001 exp:2026-12-31\n")
    assert run(path, "--fail-on-findings", "--ignorefile", ignores) == 0
    assert "ignored: 1" in capsys.readouterr().out


def test_expired_ignore_entry_no_longer_applies(tmp_path, monkeypatch):
    monkeypatch.setattr(tr, "today", lambda: tr.date(2027, 1, 1))
    path = write(tmp_path, [os_result([vuln()]), lang_result()])
    ignores = ignore_file(tmp_path, "CVE-2026-0001 exp:2026-12-31\n")
    assert run(path, "--fail-on-findings", "--ignorefile", ignores) == 1


@pytest.mark.parametrize(
    "text", ["CVE-2026-0001\n", "CVE-2026-0001 exp:soon\n", "CVE-2026-0001 exp:2026-13-40\n", "a b exp:2026-12-31\n"]
)
def test_malformed_ignore_line_fails_the_evaluation(tmp_path, text):
    path = write(tmp_path, [os_result(), lang_result()])
    assert run(path, "--ignorefile", ignore_file(tmp_path, text)) == 2


def test_missing_ignore_file_fails(tmp_path):
    path = write(tmp_path, [os_result(), lang_result()])
    assert run(path, "--ignorefile", str(tmp_path / "absent")) == 2


def test_incomplete_vulnerability_entry_fails(tmp_path):
    broken = vuln()
    del broken["Severity"]
    path = write(tmp_path, [os_result([broken]), lang_result()])
    assert run(path) == 2


def misconf(severity="HIGH", mid="AVD-DS-0002"):
    return {"ID": mid, "Severity": severity, "Status": "FAIL"}


def test_unexpired_entry_ignores_a_misconfiguration_and_a_secret(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(tr, "today", lambda: tr.date(2026, 6, 1))
    secret = {"RuleID": "aws-key", "Severity": "CRITICAL"}
    found = tr.collect_findings(
        {"Results": [config_result(items=[misconf(), misconf("LOW", "AVD-X")]), {"Secrets": [secret]}]},
        {"AVD-DS-0002", "aws-key"},
    )
    assert found.blocking == []
    assert found.ignored == 2


def test_non_blocking_severities_of_a_complete_source_report_do_not_block():
    found = tr.collect_findings({"Results": [config_result(items=[misconf("MEDIUM"), misconf("LOW")])]})
    assert found.blocking == []


@pytest.mark.parametrize(
    "result",
    [
        {"Vulnerabilities": ["not an object"]},
        {"Misconfigurations": [{"ID": "X"}]},
        {"Misconfigurations": [{"ID": "X", "Severity": "SEVERE"}]},
        {"Secrets": [{"RuleID": "r"}]},
        {"Secrets": [None]},
    ],
)
def test_malformed_finding_entries_fail_the_scan(tmp_path, result):
    path = write(tmp_path, [os_result(), lang_result(), result])
    assert run(path) == 2


def test_report_must_name_the_scanned_reference(tmp_path, capsys):
    ref = "sha256:" + "a" * 64
    path = write(tmp_path, [os_result(), lang_result()], ArtifactName=ref)
    assert run(path, "--expect-artifact", ref) == 0
    assert f"Covered artifact: {ref}" in capsys.readouterr().err
    assert run(path, "--expect-artifact", "sha256:" + "b" * 64) == 2
    assert run(write(tmp_path, [os_result(), lang_result()]), "--expect-artifact", ref) == 2


def test_source_scan_keeps_evidence_outside_checkout_and_does_not_filter_findings(tmp_path, monkeypatch):
    source = tmp_path / "checkout"
    (source / "docker").mkdir(parents=True)
    (source / "docker/Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    output = tmp_path / "evidence"
    calls = []
    run_process = subprocess.run

    def scanner(command, **kwargs):
        if command[0] == "git":
            return run_process(command, **kwargs)
        calls.append(command)
        kwargs["stdout"].write("Secret scanning is enabled\n")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(source_scan.subprocess, "run", scanner)
    assert source_scan.main(["--source", str(source), "--output", str(output)]) == 0
    assert calls[0][calls[0].index("--scanners") + 1] == "secret,misconfig"
    assert ".agents" not in calls[0][calls[0].index("--skip-dirs") + 1].split(",")
    assert "--ignore-unfixed" not in calls[0] and "--severity" not in calls[0]
    assert (output / "empty.ignore").read_text(encoding="utf-8") == ""
    assert (output / "scanner.log").is_file()
    assert source_scan.main(["--source", str(source), "--output", str(source / "bad")]) == 2
    assert len(calls) == 1


def test_source_scan_missing_target_or_failed_scanner_is_not_clean(tmp_path, monkeypatch):
    assert source_scan.main(["--source", str(tmp_path), "--output", str(tmp_path / "out")]) == 2
    source = tmp_path / "checkout"
    (source / "docker").mkdir(parents=True)
    (source / "docker/Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
    monkeypatch.setattr(source_scan.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1))
    assert source_scan.main(["--source", str(source), "--output", str(tmp_path / "out")]) == 2


def test_cheap_source_gates_block_expensive_ci_and_need_no_release_secret():
    import yaml

    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"
    jobs = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]
    gates = {"ruff", "actionlint", "manifest", "source-scan", "workflow-security"}
    for name in ("wheels", "frontend", "container"):
        assert gates <= set(jobs[name]["needs"])
    for name in ("source-scan", "workflow-security"):
        job = jobs[name]
        assert "environment" not in job and "secrets." not in json.dumps(job)
        assert job.get("permissions", {"contents": "read"}) == {"contents": "read"}
    scan = jobs["source-scan"]["steps"]
    assert any("--fail-on-findings" in step.get("run", "") for step in scan)
    security = jobs["workflow-security"]["steps"][-1]["with"]
    assert security["advanced-security"] is False and security["strict-collection"] is True


def test_script_header_uses_its_checkout_not_event_or_working_directory(tmp_path, monkeypatch, capsys):
    script = Path(ci_output.__file__).resolve()
    expected = subprocess.run(
        ["git", "-C", str(script.parent), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_SHA", "unrelated-event-commit")
    ci_output.print_header(script, "Shared CI output", "Gill-Bates", ci_output.REPO_URL)
    header = capsys.readouterr().err
    assert f"Version: {expected}\n" in header
    assert "Source: .github/scripts/ci_output.py\n" in header
    assert "unrelated-event-commit" not in header


@pytest.mark.parametrize("failure", [OSError("git unavailable"), subprocess.TimeoutExpired("git", 10)])
def test_script_header_does_not_guess_provenance_without_git(tmp_path, monkeypatch, capsys, failure):
    def unavailable(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr(ci_output.subprocess, "run", unavailable)
    monkeypatch.setenv("GITHUB_SHA", "unrelated-event-commit")
    ci_output.print_header(tmp_path / "script.py", "CI tool", "Gill-Bates", ci_output.REPO_URL)
    header = capsys.readouterr().err
    assert "Version: unknown\n" in header and "Source: unknown\n" in header
    assert "unrelated-event-commit" not in header


def test_agent_banner_masks_non_rfc1918_addresses_and_sends_no_datagram(monkeypatch, capsys):
    calls = []
    probe = SimpleNamespace(
        connect=calls.append,
        getsockname=lambda: ("203.0.113.45", 1234),
    )

    class SocketContext:
        def __enter__(self):
            return probe

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(ci_output.socket, "socket", lambda *_args: SocketContext())
    monkeypatch.setattr(ci_output, "private_addresses", lambda: ["10.20.30.40", ci_output.MASKED])
    monkeypatch.setattr(ci_output.shutil, "which", lambda _name: None)
    ci_output.print_agent_banner()
    banner = capsys.readouterr().err
    assert "Agent Private IP: 10.20.30.40\n" in banner
    assert f"Agent Outbound IP: {ci_output.MASKED}\n" in banner
    assert "203.0.113.45" not in banner
    assert calls == [("192.0.2.1", 9)]
    for address in ("127.0.0.1", "169.254.1.1", "100.64.0.1", "::1", "2001:db8::1"):
        assert ci_output.mask_address(address) == ci_output.MASKED
    for address in ("10.0.0.1", "172.16.0.1", "192.168.1.1"):
        assert ci_output.mask_address(address) == address


def test_agent_banner_reports_unavailable_network_without_failing(monkeypatch, capsys):
    def unavailable(*_args):
        raise OSError("no network")

    monkeypatch.setattr(ci_output.socket, "socket", unavailable)
    monkeypatch.setattr(ci_output, "private_addresses", lambda: None)
    monkeypatch.setattr(ci_output.shutil, "which", lambda _name: None)
    ci_output.print_agent_banner()
    banner = capsys.readouterr().err
    assert "Agent Private IP: not available" in banner
    assert "Agent Outbound IP: not available\n" in banner


def test_docs_build_input_output_and_cleanup_stay_outside_checkout(tmp_path):
    import importlib

    import yaml

    root = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((root / ".github/workflows/docs-build.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["build"]["steps"]
    prepare = next(step for step in steps if step["name"] == "Prepare isolated documentation input")
    build = next(step for step in steps if step["name"] == "Build documentation")
    cleanup = next(step for step in steps if step["name"] == "Clean documentation input and output")
    source, runner = tmp_path / "checkout", tmp_path / "runner"
    source.mkdir()
    runner.mkdir()
    for name in ("docs", ".git"):
        (source / name).mkdir()
    (source / "docs/index.md").write_text("# Home\n", encoding="utf-8")
    for name, text in (
        ("zensical.toml", (root / "zensical.toml").read_text(encoding="utf-8")),
        ("CHANGELOG.md", "# Changes\n"),
        ("LICENSE", "License\n"),
    ):
        (source / name).write_text(text, encoding="utf-8")
    env = {**os.environ, "RUNNER_TEMP": str(runner)}
    assert prepare["run"] == "python3 .github/scripts/docs-prepare-input.py"
    importlib.import_module("docs-prepare-input").prepare(source, runner)
    work = runner / "docs-build"
    assert (work / "zensical.toml").read_bytes() == (source / "zensical.toml").read_bytes()
    assert (work / "docs/changelog.md").read_bytes() == (source / "CHANGELOG.md").read_bytes()
    assert (work / "docs/license.md").read_bytes() == (source / "LICENSE").read_bytes()
    assert (work / ".git").is_dir()
    assert build["run"] == "bash .github/scripts/docs-build.sh"
    script = (root / ".github/scripts/docs-build.sh").read_text(encoding="utf-8")
    assert 'cd "${RUNNER_TEMP:?}/docs-build"' in script
    assert "zensical build --config-file zensical.toml --strict --clean" in script
    assert next(step for step in steps if step["name"] == "Upload artifact")["with"]["path"] == (
        "${{ runner.temp }}/docs-build/site"
    )
    assert cleanup["if"] == "always()"
    subprocess.run(["bash", "-euo", "pipefail", "-c", cleanup["run"]], cwd=source, env=env, check=True)
    assert not work.exists()
    assert not (source / "docs/changelog.md").exists() and not (source / "site").exists()


@pytest.mark.parametrize("name", ["ci.yml", "docs-build.yml", "ui-audit.yml", "wheels.yml"])
def test_ci_jobs_use_the_shared_bootstrap_as_the_first_step(name):
    import yaml

    path = Path(__file__).resolve().parents[1] / ".github/workflows" / name
    text = path.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert "github.run_number" in workflow["run-name"]
    for job in workflow["jobs"].values():
        if "steps" not in job:
            continue
        assert job["steps"][0]["uses"] == "$/.github"
        assert not any(step.get("run") == "python3 .github/scripts/ci_output.py" for step in job["steps"])


@pytest.mark.parametrize("missing", [None, "runtime", "dev"])
def test_lock_coverage_requires_runtime_and_development_package_identities(tmp_path, missing):
    lock = tmp_path / "uv.lock"
    lock.write_text(
        "\n".join(
            f'[[package]]\nname="{name}"\nversion="1.0"\nsource={{registry="https://pypi.org/simple"}}'
            for name in ("runtime", "dev")
        ),
        encoding="utf-8",
    )
    packages = [{"Name": name, "Version": "1.0"} for name in ("runtime", "dev") if name != missing]
    path = write(tmp_path, [{"Target": "uv.lock", "Class": "lang-pkgs", "Packages": packages}])
    assert run(path, "--expect-target", "uv.lock", "--lock-input", str(lock), classes=("lang-pkgs",)) == (
        0 if missing is None else 2
    )


def test_lock_scan_reports_non_registry_and_native_coverage_gaps_without_inventing_findings(tmp_path, capsys):
    lock = tmp_path / "uv.lock"
    lock.write_text(
        '[[package]]\nname="jinja2"\nversion="3.1.6"\nsource={registry="https://pypi.org/simple"}\n'
        '[[package]]\nname="private"\nversion="1.0"\nsource={git="https://example.invalid/private"}\n',
        encoding="utf-8",
    )
    path = write(tmp_path, [{**frozen_result(), "Target": "uv.lock"}])
    assert (
        run(
            path,
            "--expect-target",
            "uv.lock",
            "--lock-input",
            str(lock),
            "--summary-title",
            "Lock",
            classes=("lang-pkgs",),
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Not scanned" in out and "private==1.0" in out and "metadata-free" in out
    assert run(path, "--expect-target", "wrong.lock", "--lock-input", str(lock), classes=("lang-pkgs",)) == 2


def test_dependency_scan_is_complete_install_free_and_outside_checkout(tmp_path, monkeypatch):
    source = tmp_path / "checkout"
    source.mkdir()
    lock = source / "uv.lock"
    lock.write_text('[[package]]\nname="dev"\nversion="1.0"\n', encoding="utf-8")
    calls = []
    monkeypatch.setattr(
        ci_dependency_scan.subprocess,
        "run",
        lambda command, **_kwargs: calls.append(command) or SimpleNamespace(returncode=0),
    )
    output = tmp_path / "evidence"
    assert ci_dependency_scan.scan(lock, output) == 0
    assert (output / "input/uv.lock").read_bytes() == lock.read_bytes()
    command = calls[0]
    assert command[:4] == ["trivy", "fs", "--scanners", "vuln"]
    assert "--include-dev-deps" in command and "--list-all-pkgs" in command
    assert "--ignore-unfixed" not in command and "--severity" not in command
    assert (output / "empty.ignore").read_text(encoding="utf-8") == ""
    with pytest.raises(ValueError, match="outside"):
        ci_dependency_scan.scan(lock, source / "evidence")
    monkeypatch.setattr(ci_dependency_scan.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1))
    assert ci_dependency_scan.scan(lock, tmp_path / "failed-evidence") == 2


@pytest.mark.parametrize("text", ["", "[bad", 'package=["not a record"]'])
def test_malformed_lock_input_is_scanner_failure(tmp_path, text):
    lock = tmp_path / "uv.lock"
    lock.write_text(text, encoding="utf-8")
    path = write(tmp_path, [{**frozen_result(), "Target": "uv.lock"}])
    assert run(path, "--expect-target", "uv.lock", "--lock-input", str(lock), classes=("lang-pkgs",)) == 2


def test_ci_shellcheck_includes_every_extracted_release_script():
    import yaml

    root = Path(__file__).resolve().parents[1]
    jobs = yaml.safe_load((root / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    step = next(step for step in jobs["container"]["steps"] if step["name"] == "shellcheck")
    assert ".github/scripts/release-*.sh" in step["run"] and "shellcheck -x" in step["run"]
