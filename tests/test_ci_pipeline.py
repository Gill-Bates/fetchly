#!/usr/bin/env python3
#
# tests/test_ci_pipeline.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""The wheel admission and shared first-step bootstrap are fail-closed CI contracts."""

import hashlib
import importlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import ci_gate
import ci_output
import private_wheel_consumer
import pytest
import wheel_build
import wheel_matrix
import yaml

admission = importlib.import_module("ci-admission")
essentia = importlib.import_module("ci-check-essentia")
docs_input = importlib.import_module("docs-prepare-input")
release_meta = importlib.import_module("release_meta")
ui_summary = importlib.import_module("ui-summarise")
trivy_installer = importlib.import_module("install-trivy")
ROOT = Path(__file__).resolve().parents[1]


def test_toolkit_outputs_keep_data_stdout_and_safe_logs_stderr(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("CI_TOOLKIT_PHASE", raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    target = tmp_path / "outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(target))
    ci_output.log("warning", "::error::untrusted\n##vso[task.setvariable]100%")
    ci_output.write_outputs({"version": "2.0.0"})
    captured = capsys.readouterr()
    assert captured.out == target.read_text(encoding="utf-8") == "version=2.0.0\n"
    assert captured.err == "::warning::: :error::untrusted ## vso[task.setvariable]100%25\n"
    with pytest.raises(ValueError):
        ci_output.write_outputs({"version": "2.0.0\nforged=yes"})
    assert target.read_text(encoding="utf-8") == "version=2.0.0\n"


def test_toolkit_is_mandatory_except_explicit_pre_wheel_bootstrap(monkeypatch, capsys):
    original = importlib.import_module("builtins").__import__

    def without_toolkit(name, *args, **kwargs):
        if name == "gillbates_ci_toolkit":
            raise ModuleNotFoundError("Toolkit is absent")
        return original(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", without_toolkit)
    monkeypatch.delenv("CI_TOOLKIT_PHASE", raising=False)
    with pytest.raises(ModuleNotFoundError):
        ci_output.log("info", "Not optional")
    monkeypatch.setenv("CI_TOOLKIT_PHASE", "bootstrap")
    ci_output.log("info", "Early bootstrap")
    assert capsys.readouterr().err == "Early bootstrap\n"
    with pytest.raises(ModuleNotFoundError):
        ci_gate.aggregate(json.dumps({name: {"result": "success"} for name in ci_gate.REQUIRED_JOBS}))


def test_compiled_toolkit_adapter_validates_installed_wheel():
    adapter = importlib.import_module("ci-toolkit")
    identity = adapter.require_compiled_toolkit(ROOT / "uv.lock")
    assert identity == {"version": "0.1.0", "source_commit": "59d79eb1bb9bfa3db8da5821d25f954505b826ee"}


def test_compiled_toolkit_adapter_rejects_source_install(monkeypatch):
    adapter = importlib.import_module("ci-toolkit")
    monkeypatch.setattr(
        adapter, "distribution", lambda _name: SimpleNamespace(version="0.1.0", read_text=lambda _file: "{}")
    )
    with pytest.raises(ValueError, match="verified wheel"):
        adapter.require_compiled_toolkit(ROOT / "uv.lock")


@pytest.fixture
def runtime_probe_environment(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    app = tmp_path / "app/utils"
    app.mkdir(parents=True)
    (app / "version.py").write_text(
        "import os\n"
        'def get_version(): return os.environ.get("PROBE_VERSION", "2.0.0")\n'
        'def get_build_info(): return os.environ.get("PROBE_BUILD", "revision")\n'
        'def get_ffmpeg_version(): return os.environ.get("PROBE_FFMPEG", "8.0")\n'
        'def get_js_runtime_version(): return "2.0"\n'
        'def get_wavesurfer_version(): return "7.0"\n'
        'def get_ytdlp_ejs_version(): return "0.3"\n'
        'def get_ytdlp_version(): return "2026.12.26"\n',
        encoding="utf-8",
    )
    (tmp_path / ".essentia-commit").write_text("native-revision\n", encoding="utf-8")
    docker = tools / "docker"
    docker.write_text(
        f"#!{sys.executable}\n"
        "import json, os, subprocess, sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "Path(os.environ['CALLS']).write_text(json.dumps(args), encoding='utf-8')\n"
        "assert args.pop(0) == 'exec'\n"
        "env = dict(os.environ)\n"
        "env.pop('CI_TOOLKIT_PHASE', None)\n"
        "env.pop('PYTHONPATH', None)\n"
        "while args[0] in ('-i', '-e'):\n"
        "    if args.pop(0) == '-e':\n"
        "        name, value = args.pop(0).split('=', 1)\n"
        "        env[name] = value\n"
        "assert args.pop(0) == 'probe-container'\n"
        "scripts = Path(os.environ['PROBE_SCRIPTS'])\n"
        "root = os.environ['PROBE_ROOT']\n"
        "if args[0] == '/entrypoint.sh':\n"
        "    assert args[:2] == ['/entrypoint.sh', 'python']\n"
        "    env['PYTHONPATH'] = root\n"
        "    code = ('import importlib.util, runpy, sys; '"
        "'assert importlib.util.find_spec(\"gillbates_ci_toolkit\") is None; '"
        "'sys.prefix = sys.argv[1]; sys.path.insert(0, sys.argv[2]); '"
        "'runpy.run_path(sys.argv[3], run_name=\"__main__\")')\n"
        "    command = [sys.executable, '-S', '-c', code, root, str(scripts), str(scripts / Path(args[2]).name)]\n"
        "    result = subprocess.run(command, env=env, check=False)\n"
        "else:\n"
        "    assert args == ['bash', '-s']\n"
        "    body = sys.stdin.read().replace('find /venv /app /tmp', 'find ' + root)\n"
        "    body = body.replace('/release-checks', str(scripts))\n"
        "    result = subprocess.run(args, input=body, text=True, env=env, check=False)\n"
        "sys.exit(result.returncode)\n",
        encoding="utf-8",
    )
    docker.chmod(0o700)
    python = tools / "python3"
    python.write_text(f'#!/usr/bin/env bash\nexec {shlex.quote(sys.executable)} "$@"\n', encoding="utf-8")
    python.chmod(0o700)
    compiler = tools / "gcc"
    compiler.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    compiler.chmod(0o700)
    return {
        **os.environ,
        "PATH": f"{tools}:{os.environ['PATH']}",
        "CALLS": str(tmp_path / "calls"),
        "PROBE_ROOT": str(tmp_path),
        "PROBE_SCRIPTS": str(ROOT / ".github/scripts"),
        "RUNNER_TEMP": str(tmp_path),
        "CONTAINER_NAME": "probe-container",
        "VERSION": "2.0.0",
        "VCS_REF": "revision",
        "IMAGE_SUFFIX": "test-amd64",
        "ARCH": "amd64",
        "CI_TOOLKIT_PHASE": "ready",
    }


@pytest.mark.parametrize(
    "probe, diagnostic",
    [
        ({}, "Toolchain and build metadata OK"),
        ({"PROBE_VERSION": "1.0.0"}, "VERSION is '1.0.0', expected '2.0.0'"),
        ({"PROBE_BUILD": "other"}, "BUILD_INFO is 'other', expected 'revision'"),
        ({"PROBE_FFMPEG": "unavailable"}, "ffmpeg does not resolve inside the running image"),
    ],
)
def test_release_toolchain_probe_without_toolkit_keeps_validation(runtime_probe_environment, probe, diagnostic):
    env = {**runtime_probe_environment, **probe}
    result = subprocess.run(
        ["bash", str(ROOT / ".github/scripts/release-verify-toolchain.sh")],
        cwd=env["PROBE_ROOT"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == (1 if probe else 0), result.stderr
    assert diagnostic in result.stderr and result.stdout == ""
    assert "ModuleNotFoundError" not in result.stderr
    args = json.loads(Path(env["CALLS"]).read_text(encoding="utf-8"))
    assert args[:4] == ["exec", "-i", "-e", "CI_TOOLKIT_PHASE=bootstrap"]
    assert "EXPECTED_VERSION=2.0.0" in args and "EXPECTED_BUILD_INFO=revision" in args
    assert args[-4:] == ["probe-container", "/entrypoint.sh", "python", "/release-checks/release-probe-toolchain.py"]
    assert env["CI_TOOLKIT_PHASE"] == "ready"


@pytest.mark.parametrize("script", ["release-record-toolchain.sh", "release-verify-clean-image.sh"])
def test_release_record_and_clean_image_without_toolkit_preserve_output(runtime_probe_environment, script):
    env = runtime_probe_environment
    result = subprocess.run(
        ["bash", str(ROOT / ".github/scripts" / script)],
        cwd=env["PROBE_ROOT"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    args = json.loads(Path(env["CALLS"]).read_text(encoding="utf-8"))
    assert args[:4] == ["exec", "-i", "-e", "CI_TOOLKIT_PHASE=bootstrap"]
    assert env["CI_TOOLKIT_PHASE"] == "ready"
    assert result.stdout == "" and "ModuleNotFoundError" not in result.stderr
    if script == "release-record-toolchain.sh":
        assert result.returncode == 0, result.stderr
        recorded = (Path(env["RUNNER_TEMP"]) / "toolchain/test-amd64.txt").read_text(encoding="utf-8")
        assert "fetchly=2.0.0\n" in recorded and "essentia-commit=native-revision\n" in recorded
        assert all("=" in line for line in recorded.splitlines())
        assert "Script:" not in recorded and "Script: release-record-versions.py" in result.stderr
        assert args[-1] == "/release-checks/release-record-versions.py"
    else:
        assert result.returncode == 1
        assert f"build tool in image: {Path(env['PROBE_ROOT']) / 'bin/gcc'}" in result.stderr
        assert "no compiler, build tree or wheel leftovers" not in result.stderr
        assert args[-3:] == ["probe-container", "bash", "-s"]


def trivy_archive(tmp_path, *, name="trivy", kind=tarfile.REGTYPE, machine=62, duplicate=False):
    archive = tmp_path / "trivy.tar.gz"
    body = b"\x7fELF\x02\x01" + bytes(12) + machine.to_bytes(2, "little") + b"binary"
    with tarfile.open(archive, "w:gz") as bundle:
        member = tarfile.TarInfo(name)
        member.type = kind
        member.size = len(body) if kind == tarfile.REGTYPE else 0
        for _ in range(2 if duplicate else 1):
            bundle.addfile(member, io.BytesIO(body) if kind == tarfile.REGTYPE else None)
    return archive, hashlib.sha256(archive.read_bytes()).hexdigest()


@pytest.mark.parametrize("system,machine", [("Darwin", "x86_64"), ("Linux", "armv7l"), ("Linux", "../amd64")])
def test_trivy_installer_rejects_unsupported_platform_before_download(system, machine):
    with pytest.raises(ValueError, match="requires Linux"):
        trivy_installer.asset(system, machine)


def test_trivy_installer_rejects_tamper_before_binary_execution(tmp_path, monkeypatch):
    archive, checksum = trivy_archive(tmp_path)
    archive.write_bytes(archive.read_bytes() + b"tampered")
    monkeypatch.setattr(trivy_installer.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("Executed binary"))
    with pytest.raises(ValueError, match="SHA-256"):
        trivy_installer.unpack(archive, tmp_path / "trivy", checksum, 62)
    assert not (tmp_path / "trivy").exists()


@pytest.mark.parametrize(
    "options", [{"name": "../trivy"}, {"kind": tarfile.SYMTYPE}, {"machine": 183}, {"duplicate": True}]
)
def test_trivy_installer_rejects_unsafe_archive_and_wrong_architecture(tmp_path, options):
    archive, checksum = trivy_archive(tmp_path, **options)
    with pytest.raises(ValueError):
        trivy_installer.unpack(archive, tmp_path / "trivy", checksum, 62)
    assert not (tmp_path / "trivy").exists()


def test_trivy_installer_extracts_only_regular_matching_binary(tmp_path):
    archive, checksum = trivy_archive(tmp_path)
    destination = tmp_path / "trivy"
    trivy_installer.unpack(archive, destination, checksum, 62)
    assert destination.read_bytes().startswith(b"\x7fELF")
    assert destination.stat().st_mode & 0o777 == 0o700


def test_trivy_installer_wrong_version_cleans_up_without_publishing_path(tmp_path, monkeypatch):
    monkeypatch.setattr(trivy_installer, "download", lambda _name, path: path.write_bytes(b"archive"))
    monkeypatch.setattr(trivy_installer, "unpack", lambda _archive, path, *_args: path.write_bytes(b"binary"))
    monkeypatch.setattr(trivy_installer.platform, "system", lambda: "Linux")
    monkeypatch.setattr(trivy_installer.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(trivy_installer, "print_header", lambda *_args: None)
    monkeypatch.setattr(
        trivy_installer.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(stdout="Version: 0.70.0\n")
    )
    channel = tmp_path / "github-path"
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("GITHUB_PATH", str(channel))
    assert trivy_installer.main() == 1
    assert not channel.exists() and not list(tmp_path.glob("trivy-install-*"))


def test_every_scan_job_uses_one_verified_installer_and_all_actions_skip_setup():
    installer = "python3 .github/scripts/install-trivy.py"
    for name, job_name in (
        ("ci.yml", "source-scan"),
        ("docs-build.yml", "security-scan"),
        ("docker-build.yml", "build"),
    ):
        workflow = yaml.safe_load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"))
        steps = workflow["jobs"][job_name]["steps"]
        indices = [index for index, step in enumerate(steps) if step.get("run") == installer]
        assert len(indices) == 1
        assert not any("setup-trivy@" in step.get("uses", "") for step in steps)
        for index, step in enumerate(steps):
            if "trivy-action@" in step.get("uses", ""):
                assert indices[0] < index
                assert step["with"]["skip-setup-trivy"] is True
                assert step["with"]["cache-dir"] == "${{ runner.temp }}/trivy-cache"
                assert step["with"]["scanners"] == "vuln"
                assert step["with"]["list-all-pkgs"] is True
                assert "version" not in step["with"] and "TRIVY_CMD" not in step.get("env", {})


def test_trivy_installer_publishes_only_verified_job_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(trivy_installer.platform, "system", lambda: "Linux")
    monkeypatch.setattr(trivy_installer.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(trivy_installer, "print_header", lambda *_args: None)
    monkeypatch.setattr(trivy_installer, "download", lambda _name, path: path.write_bytes(b"archive"))
    monkeypatch.setattr(trivy_installer, "unpack", lambda _archive, path, *_args: path.write_bytes(b"binary"))
    monkeypatch.setattr(
        trivy_installer.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(stdout="Version: 0.77.0\n")
    )
    channel = tmp_path / "github-path"
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("GITHUB_PATH", str(channel))
    assert trivy_installer.main() == 0
    directory = Path(channel.read_text(encoding="utf-8").strip())
    assert directory.is_relative_to(tmp_path) and (directory / "trivy").read_bytes() == b"binary"
    assert not (directory / "release.tar.gz").exists()
    channel.unlink()
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path) + "\nforeign")
    assert trivy_installer.main() == 1 and not channel.exists()


def test_actionlint_exceptions_accept_only_the_approved_complete_diagnostics():
    script = (ROOT / ".github/scripts/ci-workflow-lint.sh").read_text(encoding="utf-8")
    command = script.split("    actionlint ", 1)[1].split("2>&1", 1)[0].replace("\\\n", " ")
    tokens = shlex.split(command)
    patterns = [re.compile(tokens[index + 1]) for index, token in enumerate(tokens) if token == "-ignore"]
    messages = (
        (
            'specifying action "$/.github" in invalid format because ref is missing. available formats are '
            '"{owner}/{repo}@{ref}" or "{owner}/{repo}/{path}@{ref}"'
        ),
        'unexpected key "queue" for "concurrency" section. expected one of "cancel-in-progress", "group"',
    )
    for message in messages:
        assert any(pattern.fullmatch(message) for pattern in patterns)
    rejected = (
        messages[0].replace("$/.github", "$/.untrusted"),
        messages[1].replace('"queue"', '"unknown-key"'),
        "invalid workflow expression in concurrency.queue",
        *(message + " additional diagnostic" for message in messages),
    )
    for message in rejected:
        assert not any(pattern.search(message) for pattern in patterns)


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"arch": "amd64"}, {"arch": "amd64"}],
        [{"arch": "unknown"}],
        [{"arch": "arm64", "runner": "ubuntu-26.04"}],
        [{"arch": "amd64", "platform": "linux/arm64"}],
        [None],
    ],
)
def test_wheel_admission_rejects_empty_duplicate_unknown_and_swapped_variants(rows):
    with pytest.raises(ValueError):
        wheel_matrix.matrix(json.dumps(rows))


def test_full_release_matrix_is_accepted_without_forwarding_arbitrary_fields():
    rows = [{**variant, "test_image": "untrusted", "timeout": 180} for variant in wheel_matrix.VARIANTS.values()]
    assert wheel_matrix.matrix(json.dumps(rows)) == {"include": list(wheel_matrix.VARIANTS.values())}
    assert wheel_matrix.matrix('[{"arch":"amd64"}]') == {"include": [wheel_matrix.VARIANTS["amd64"]]}


def test_bootstrap_checks_tools_sets_all_temp_variables_and_keeps_workspace_unchanged(tmp_path, monkeypatch):
    env_file = tmp_path / "environment"
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("GITHUB_ENV", str(env_file))
    monkeypatch.setenv("CI_REQUIRED_TOOLS", "git,bash")
    monkeypatch.setattr(ci_output, "print_agent_banner", lambda: None)
    monkeypatch.setattr(ci_output.shutil, "which", lambda name: f"/bin/{name}")
    assert ci_output.bootstrap() == 0
    text = env_file.read_text(encoding="utf-8")
    assert "CI_TOOLKIT_PHASE=bootstrap\n" in text
    for key in ("TMPDIR", "TMP", "TEMP"):
        assert f"{key}={tmp_path}\n" in text
    env_file.unlink()
    monkeypatch.setattr(ci_output.shutil, "which", lambda _name: None)
    assert ci_output.bootstrap() == 1
    assert not env_file.exists()


def test_action_header_fallback_requires_same_repository_root_and_valid_sha(tmp_path, monkeypatch):
    root = tmp_path / "action"
    script = root / "scripts/ci_output.py"
    monkeypatch.setenv("CI_SCRIPT_ROOT", str(root))
    monkeypatch.setenv("CI_SCRIPT_REPOSITORY", "owner/project")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/project")
    monkeypatch.setenv("CI_SCRIPT_SHA", "a" * 64)
    assert ci_output.action_provenance(script) == (
        "a" * 64 + " (from same-repository action)",
        ".github/scripts/ci_output.py",
    )
    assert ci_output.action_provenance(tmp_path / "foreign.py") == ("unknown", "unknown")
    monkeypatch.setenv("CI_SCRIPT_REPOSITORY", "foreign/repository")
    assert ci_output.action_provenance(script) == ("unknown", "unknown")


def test_composite_bootstrap_requires_no_checkout_or_credentials():
    action = yaml.safe_load((ROOT / ".github/action.yml").read_text(encoding="utf-8"))
    steps = action["runs"]["steps"]
    assert action["runs"]["using"] == "composite"
    assert len(steps) == 1 and "--bootstrap" in steps[0]["run"]
    assert steps[0]["env"]["CI_SCRIPT_ROOT"] == "${{ github.action_path }}"
    assert "secrets." not in json.dumps(action) and "checkout" not in json.dumps(steps)


def test_wheel_build_uses_only_validated_platform_and_buildkit_secret(tmp_path):
    source = tmp_path / "checkout"
    output = tmp_path / "wheels"
    command = wheel_build.command("linux/amd64", output, source)
    assert command[command.index("--secret") + 1] == "id=python_libraries_token,env=RELEASE_TOKEN"
    assert "--build-arg" not in command
    with pytest.raises(ValueError, match="outside"):
        wheel_build.command("linux/amd64", source / "wheels", source)
    with pytest.raises(ValueError, match="supported"):
        wheel_build.command("linux/unknown", output, source)


def test_consumer_wrapper_preserves_verifier_args_and_failure(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        private_wheel_consumer.subprocess,
        "run",
        lambda command, **_kwargs: calls.append(command) or SimpleNamespace(returncode=7),
    )
    assert private_wheel_consumer.main(["--lock", "uv.lock", "verify", "wheel-artifact"]) == 7
    verifier = [command for command in calls if len(command) > 1 and command[1].endswith("tools/private_wheels.py")]
    assert len(verifier) == 1
    assert verifier[0][2:] == ["--lock", "uv.lock", "verify", "wheel-artifact"]
    assert capsys.readouterr().err.startswith("Script: private_wheel_consumer.py\n")


@pytest.mark.parametrize("event, ref", [("pull_request", "refs/pull/1/merge"), ("push", "refs/heads/main")])
def test_required_pr_and_main_runs_never_consult_duplicate_admission(event, ref, monkeypatch):
    monkeypatch.setattr(admission.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("Unexpected API lookup"))
    assert admission.admit(event, ref, "owner/project", "a" * 64) == "run"


@pytest.mark.parametrize("head_sha, base, expected", [("a" * 64, "main", "duplicate"), ("b" * 64, "main", "run")])
def test_feature_push_deduplicates_only_an_exact_same_repository_pr(head_sha, base, expected, monkeypatch):
    rows = [
        {
            "state": "open",
            "head": {"ref": "feature/topic", "sha": head_sha, "repo": {"full_name": "owner/project"}},
            "base": {"ref": base, "repo": {"full_name": "owner/project"}},
        }
    ]
    calls = []
    monkeypatch.setattr(
        admission.subprocess,
        "run",
        lambda command, **kwargs: (
            calls.append((command, kwargs)) or SimpleNamespace(returncode=0, stdout=json.dumps(rows))
        ),
    )
    assert admission.admit("push", "refs/heads/feature/topic", "owner/project", "a" * 64) == expected
    assert calls[0][0][:4] == ["gh", "api", "--method", "GET"]
    assert "feature%2Ftopic" in calls[0][0][-1] and calls[0][1]["timeout"] == 30


@pytest.mark.parametrize("response", ["[]", "{}", '[{"head":null}]', "not-json"])
def test_feature_admission_retains_no_pr_pushes_and_rejects_malformed_lookup(response, monkeypatch):
    monkeypatch.setattr(
        admission.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout=response,
        ),
    )
    if response == "[]":
        assert admission.admit("push", "refs/heads/topic", "owner/project", "a" * 64) == "run"
    else:
        with pytest.raises(ValueError):
            admission.admit("push", "refs/heads/topic", "owner/project", "a" * 64)


def test_admission_api_failure_cannot_waive_source_checks(monkeypatch):
    monkeypatch.setattr(admission.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=1))
    with pytest.raises(ValueError, match="not waived"):
        admission.admit("push", "refs/heads/topic", "owner/project", "a" * 64)


def selection_outputs(scope="full", *, event="push"):
    return {
        "state": "run",
        "scope": scope,
        "evidence": json.dumps(
            {
                "version": 1,
                "event": event,
                "sha": "a" * 64,
                "base": "b" * 64,
                "head": "a" * 64,
                "paths": [".trivyignore"] if scope == "trivy-only" else None,
            }
        ),
    }


def test_duplicate_aggregate_requires_successful_admission_and_all_jobs_explicitly_skipped():
    results = {name: {"result": "skipped"} for name in admission.REQUIRED_JOBS}
    results["admission"] = {"result": "success", "outputs": {"state": "duplicate"}}
    admission.required(json.dumps(results), "push", "refs/heads/topic", "a" * 64)
    with pytest.raises(ValueError, match="unexpected event"):
        admission.required(json.dumps(results), "pull_request", "refs/pull/1/merge", "a" * 64)
    with pytest.raises(ValueError, match="unexpected event"):
        admission.required(json.dumps(results), "push", "refs/heads/main", "a" * 64)
    results["python"]["result"] = "failure"
    with pytest.raises(ValueError, match="unexpected event or job"):
        admission.required(json.dumps(results), "push", "refs/heads/topic", "a" * 64)


def test_admitted_aggregate_keeps_complete_fail_closed_coverage():
    results = {name: {"result": "success"} for name in admission.REQUIRED_JOBS}
    results["admission"] = {"result": "success", "outputs": selection_outputs(event="pull_request")}
    admission.required(json.dumps(results), "pull_request", "refs/pull/1/merge", "a" * 64)
    results["python"]["result"] = "skipped"
    with pytest.raises(ValueError, match="python"):
        admission.required(json.dumps(results), "pull_request", "refs/pull/1/merge", "a" * 64)
    results["admission"]["result"] = "failure"
    with pytest.raises(ValueError, match="admission failed"):
        admission.required(json.dumps(results), "push", "refs/heads/topic", "a" * 64)


@pytest.mark.parametrize("ruff_result", ["failure", "success"])
def test_required_bootstrap_without_toolkit_rejects_failed_coverage_and_cannot_pass(ruff_result, monkeypatch, capsys):
    original = importlib.import_module("builtins").__import__

    def without_toolkit(name, *args, **kwargs):
        if name == "gillbates_ci_toolkit":
            raise ModuleNotFoundError("Toolkit is absent")
        return original(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", without_toolkit)
    results = {name: {"result": "success"} for name in admission.REQUIRED_JOBS}
    results["ruff"]["result"] = ruff_result
    if ruff_result == "failure":
        results["wheels"]["result"] = "skipped"
    results["admission"] = {"result": "success", "outputs": selection_outputs()}
    monkeypatch.setenv("CI_TOOLKIT_PHASE", "bootstrap")
    monkeypatch.setenv("CI_RESULTS", json.dumps(results))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_SHA", "a" * 64)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    if ruff_result == "failure":
        assert admission.main(["aggregate"]) == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "Required CI coverage failed or did not run: ruff, wheels" in captured.err
        assert "ModuleNotFoundError" not in captured.err and "Traceback" not in captured.err
    else:
        with pytest.raises(ModuleNotFoundError, match="Toolkit is absent"):
            admission.main(["aggregate"])


def test_docs_and_ui_wait_for_only_cheap_workflow_lint_before_resolution_or_wheels():
    for name, expensive in (("docs-build.yml", "resolve"), ("ui-audit.yml", "wheels")):
        jobs = yaml.safe_load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"))["jobs"]
        assert jobs[expensive]["needs"] == "cheap"
        steps = jobs["cheap"]["steps"]
        assert steps[0]["uses"] == "$/.github"
        assert any(step.get("run") == "bash .github/scripts/ci-workflow-lint.sh" for step in steps)
        assert steps[-1]["with"]["version"] == "1.33.1"
        assert "secrets." not in json.dumps(jobs["cheap"])
        assert not any("ci.yml" in job.get("uses", "") for job in jobs.values())
    assert jobs["audit"]["continue-on-error"] is True


def test_docs_link_check_resolves_pages_prefix_against_uploaded_site(tmp_path):
    workflow = yaml.safe_load((ROOT / ".github/workflows/docs-build.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["build"]["steps"]
    check = next(step for step in steps if step["name"] == "Check links")
    upload = next(step for step in steps if step["name"] == "Upload artifact")
    args = shlex.split(check["with"]["args"].replace("${{ runner.temp }}", str(tmp_path)))
    site = Path(upload["with"]["path"].replace("${{ runner.temp }}", str(tmp_path)))
    assert Path(args[args.index("--root-dir") + 1]) == site
    assert args[-1] == f"{site}/**/*.html" and check["with"]["fail"] is True
    index = args[args.index("--index-files") + 1]
    pattern, replacement = args[args.index("--remap") + 1].split()
    for path in ("/fetchly/", "/fetchly/troubleshooting/", "/fetchly/changelog/", "/fetchly/missing/"):
        uri = (site / path.lstrip("/")).as_uri()
        match = re.search(pattern, uri)
        assert match is not None
        mapped = re.sub(r"\$(\d+)", lambda token, match=match: match[int(token[1])], replacement)
        mapped += uri[match.end() :]
        expected = site / path.removeprefix("/fetchly/") / "index.html"
        assert mapped.removeprefix("file://").rstrip("/") + f"/{index}" == str(expected)
    assert re.search(pattern, (site / "fetchly-other/page").as_uri()) is None
    assert "--offline" not in args and "--scheme" not in args and "--skip-missing" not in args


def test_fragment_cleanup_requires_available_wheels_but_runs_after_partial_publication():
    jobs = yaml.safe_load((ROOT / ".github/workflows/docker-build.yml").read_text(encoding="utf-8"))["jobs"]
    cleanup = jobs["cleanup-arch-tags"]
    assert set(cleanup["needs"]) == {"meta", "wheels", "build", "publish", "create-manifest"}
    condition = " ".join(cleanup["if"].split())
    assert condition == "always() && needs.meta.result == 'success' && needs.wheels.result == 'success'"
    assert "needs.publish.result" not in condition and "needs.build.result" not in condition
    assert "needs.cleanup-arch-tags.result == 'success'" in jobs["create-release"]["if"]
    delete = next(step for step in cleanup["steps"] if step.get("name") == "Delete architecture tags")
    assert delete["env"]["DOCKERHUB_TOKEN"] == "${{ secrets.DOCKERHUB_TOKEN }}"


def test_postrelease_cleanup_requires_verified_publication_and_revalidates_intent():
    workflow = yaml.safe_load((ROOT / ".github/workflows/docker-build.yml").read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    cleanup = jobs["prune-registry"]
    assert set(cleanup["needs"]) == {"meta", "promote", "create-release"}
    assert "needs.create-release.result == 'success'" in cleanup["if"]
    assert "needs.promote.result == 'success'" in cleanup["if"]
    assert cleanup["environment"] == "release" and cleanup["runs-on"] == "ubuntu-26.04"
    assert workflow["concurrency"]["group"] == "docker-release"
    assert workflow["concurrency"]["cancel-in-progress"] is False
    assert all("prune-registry" not in job.get("needs", []) for job in jobs.values())
    download = next(
        step for step in cleanup["steps"] if step.get("name") == "Download current-run promotion cleanup intent"
    )
    assert download["with"]["name"] == "promotion-cleanup-intent"
    preview = next(step for step in cleanup["steps"] if step.get("name") == "Preview attributable registry cleanup")
    delete = next(step for step in cleanup["steps"] if step.get("name") == "Delete unreferenced superseded objects")
    assert cleanup["steps"].index(preview) < cleanup["steps"].index(delete)
    for step, mode in ((preview, "preview"), (delete, "prune")):
        assert shlex.split(step["run"])[:4] == [
            "python3",
            ".github/scripts/prune_replaced.py",
            mode,
            "$RUNNER_TEMP/registry-cleanup/cleanup-intent.json",
        ]
        assert step["env"]["DOCKERHUB_TOKEN"] == "${{ secrets.DOCKERHUB_TOKEN }}"
        assert not step.get("continue-on-error", False)
    assert "preview.json" not in delete["run"]
    assert shlex.split(delete["run"])[4:6] == ["--recovery", "$RUNNER_TEMP/registry-cleanup/checkpoint.json"]
    persist = next(step for step in cleanup["steps"] if step.get("name") == "Persist cleanup targets before deletion")
    assert cleanup["steps"].index(preview) < cleanup["steps"].index(persist) < cleanup["steps"].index(delete)
    assert persist["with"]["name"] == "registry-cleanup-checkpoint"
    assert persist["with"]["if-no-files-found"] == "error" and not persist.get("continue-on-error", False)
    restore = next(step for step in cleanup["steps"] if step.get("name") == "Restore durable cleanup checkpoint")
    assert restore["with"]["artifact-ids"] == "${{ steps.recovery.outputs.checkpoint_id }}"
    assert not restore.get("continue-on-error", False)
    evidence = next(step for step in cleanup["steps"] if step.get("name") == "Retain registry cleanup evidence")
    assert evidence["if"] == "always()" and evidence["with"]["retention-days"] == 30
    assert evidence["with"]["name"] == "registry-cleanup-evidence-${{ github.run_attempt }}"


def test_promotion_retains_cleanup_intent_after_partial_failure_without_blocking_release():
    jobs = yaml.safe_load((ROOT / ".github/workflows/docker-build.yml").read_text(encoding="utf-8"))["jobs"]
    steps = jobs["promote"]["steps"]
    promotion = next(step for step in steps if step.get("id") == "promote")
    arguments = shlex.split(promotion["run"])
    assert arguments[arguments.index("--cleanup-intent") + 1] == "$RUNNER_TEMP/cleanup-intent.json"
    upload = next(step for step in steps if step.get("name") == "Retain promotion cleanup intent")
    assert steps.index(upload) > steps.index(promotion)
    assert upload["if"] == "always() && steps.promote.outcome != 'skipped'"
    assert upload["continue-on-error"] is True
    assert upload["with"] == {
        "name": "promotion-cleanup-intent",
        "path": "${{ runner.temp }}/cleanup-intent.json",
        "retention-days": 30,
        "if-no-files-found": "warn",
    }
    assert "secrets." not in json.dumps(upload)
    assert "needs.promote.result == 'success'" in jobs["create-release"]["if"]


def test_release_build_prepares_go_after_disk_cleanup_before_native_inventory():
    jobs = yaml.safe_load((ROOT / ".github/workflows/docker-build.yml").read_text(encoding="utf-8"))["jobs"]
    steps = jobs["build"]["steps"]
    cleanup = next(i for i, step in enumerate(steps) if step.get("name") == "Free disk space")
    setup = next(i for i, step in enumerate(steps) if step.get("uses", "").startswith("actions/setup-go@"))
    inventory = next(i for i, step in enumerate(steps) if step.get("name") == "Install verified native metadata tools")
    assert cleanup < setup < inventory
    assert re.fullmatch(r"\d+\.\d+\.\d+", steps[setup]["with"]["go-version"])
    assert steps[setup]["with"]["cache"] is False


def test_docs_serializes_whole_main_publication_without_cancelling_writes():
    workflow = yaml.safe_load((ROOT / ".github/workflows/docs-build.yml").read_text(encoding="utf-8"))
    assert workflow["concurrency"] == {
        "group": (
            "docs-${{ github.workflow }}-"
            "${{ github.event_name == 'pull_request' && 'pull_request' || 'publish' }}-${{ github.ref }}"
        ),
        "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
    }
    assert workflow["jobs"]["deploy"]["concurrency"] == {"group": "pages", "cancel-in-progress": False}
    assert set(workflow["jobs"]["deploy"]["needs"]) == {"build", "security-scan"}


@pytest.mark.parametrize("namespace", [None, "", "Owner", "owner\n", "owner/other", "-owner"])
def test_release_metadata_rejects_missing_or_invalid_public_namespace_before_external_calls(monkeypatch, namespace):
    for name, value in {
        "GITHUB_REF_TYPE": "tag",
        "GITHUB_REF_NAME": "v2.0.0",
        "GITHUB_SHA": "a" * 64,
        "GITHUB_REPOSITORY": "owner/fetchly",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("DOCKERHUB_NAMESPACE", raising=False)
    if namespace is not None:
        monkeypatch.setenv("DOCKERHUB_NAMESPACE", namespace)
    monkeypatch.setattr(release_meta, "print_header", lambda *_args: None)
    monkeypatch.setattr(
        release_meta.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("Unexpected external call")
    )
    assert release_meta.main() == 1


def test_release_metadata_outputs_one_public_image_without_publish_credentials(monkeypatch):
    for name, value in {
        "GITHUB_REF_TYPE": "tag",
        "GITHUB_REF_NAME": "v2.0.0",
        "GITHUB_SHA": "a" * 64,
        "GITHUB_REPOSITORY": "owner/fetchly",
        "DOCKERHUB_NAMESPACE": "image-owner",
    }.items():
        monkeypatch.setenv(name, value)
    for name in ("DOCKERHUB_USERNAME", "DOCKERHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(release_meta, "print_header", lambda *_args: None)
    monkeypatch.setattr(release_meta.subprocess, "run", lambda *_args, **_kwargs: SimpleNamespace(returncode=0))
    monkeypatch.setattr(release_meta, "gate_pages", lambda _repository, _sha: [])
    monkeypatch.setattr(release_meta, "successful_gate", lambda _pages, _sha: {"id": 7})
    outputs = {}
    monkeypatch.setattr(release_meta, "write_outputs", outputs.update)
    assert release_meta.main() == 0
    assert outputs["image_name"] == "image-owner/fetchly"


def test_release_jobs_reuse_public_image_and_keep_matching_credentials_protected(tmp_path):
    workflow = yaml.safe_load((ROOT / ".github/workflows/docker-build.yml").read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    attest = jobs["attest"]
    assert attest["runs-on"] == "${{ matrix.runner }}"
    assert attest["strategy"]["matrix"] == "${{ fromJSON(needs.meta.outputs.matrix) }}"
    assert attest["env"]["ARCH"] == "${{ matrix.image_suffix }}"
    download = next(step for step in attest["steps"] if step.get("name") == "Download current-run toolkit wheels")
    assert download["with"]["name"] == "wheels-${{ env.ARCH || 'amd64' }}"
    meta = next(step for step in jobs["meta"]["steps"] if step.get("id") == "meta")
    assert meta["env"]["DOCKERHUB_NAMESPACE"] == "${{ vars.DOCKERHUB_USERNAME }}"
    assert jobs["meta"]["outputs"]["image_name"] == "${{ steps.meta.outputs.image_name }}"
    for name, job in jobs.items():
        if "IMAGE_NAME" in job.get("env", {}):
            expected = (
                "${{ format('docker.io/{0}', needs.meta.outputs.image_name) }}"
                if name == "attest"
                else "${{ needs.meta.outputs.image_name }}"
            )
            assert job["env"]["IMAGE_NAME"] == expected
        if any("secrets.DOCKERHUB_" in json.dumps(step) for step in job.get("steps", [])):
            assert job["environment"] == "release"
            guard = next(step for step in job["steps"] if step.get("name") == "Verify registry identity")
            assert guard["env"] == {
                "CANONICAL_IMAGE": "${{ needs.meta.outputs.image_name }}",
                "DOCKERHUB_USERNAME": "${{ secrets.DOCKERHUB_USERNAME }}",
            }
            for username, expected in (("image-owner", 0), ("other-owner", 1), ("", 1)):
                result = subprocess.run(
                    ["bash", "-c", guard["run"]],
                    cwd=tmp_path,
                    env={"CANONICAL_IMAGE": "image-owner/fetchly", "DOCKERHUB_USERNAME": username},
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert result.returncode == expected
    assert "secrets.DOCKERHUB_" not in json.dumps(jobs["build"])
    assert "environment" not in jobs["build"]


def test_release_build_loads_oci_once_and_archive_keeps_the_checked_identity(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    calls = tmp_path / "calls"
    docker = tools / "docker"
    docker.write_text(
        '#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$CALLS"\n'
        'if [[ "$1 $2" == "image save" ]]; then printf "checked-image" > "$5"; fi\n'
        'if [[ "$1 $2" == "image inspect" ]]; then printf "%s\\n" "$IMAGE_ID"; fi\n',
        encoding="utf-8",
    )
    docker.chmod(0o700)
    env = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "CALLS": str(calls), "RUNNER_TEMP": str(tmp_path)}
    for key in (
        "WHEELS_DIR",
        "PLATFORM",
        "APT_CACHE_DATE",
        "VERSION",
        "VCS_REF",
        "BUILD_DATE",
        "PYTHON_BASE",
        "ESSENTIA_REF",
        "FFTW_VERSION",
        "FFTW_MD5",
        "FFMPEG_RELEASE_URL",
        "FFMPEG_SERIES",
        "YTDLP_VERSION",
        "YTDLP_EJS_VERSION",
        "DENO_VERSION",
        "WAVESURFER_VERSION",
        "IMAGE_SUFFIX",
        "SOURCE_REPOSITORY",
    ):
        env[key] = "test"
    image_id = "sha256:" + "a" * 64
    env.update(IMAGE_ID=image_id, IMAGE_NAME="image-owner/fetchly", TEST_IMAGE="fetchly:test", ARCH="amd64")
    for name in ("release-build-image.sh", "release-save-image.sh", "release-load-image.sh"):
        result = subprocess.run(
            ["bash", str(ROOT / ".github/scripts" / name)],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stderr
    recorded = calls.read_text(encoding="utf-8").splitlines()
    build = recorded[0].split()
    assert build[:2] == ["buildx", "build"]
    assert build[build.index("--output") + 1] == "type=docker,oci-mediatypes=true"
    assert "--load" not in build and "--push" not in build
    assert sum(line.startswith("buildx build ") for line in recorded) == 1
    assert recorded[1] == f"image save {image_id} -o {tmp_path}/checked-image/image.tar"
    assert recorded[-1] == f"tag {image_id} image-owner/fetchly:test-amd64"
    assert (tmp_path / "checked-image/image-id").read_text() == image_id
    assert (tmp_path / "checked-image/image.tar").read_bytes() == b"checked-image"


def test_ci_admission_orders_every_root_gate_without_hiding_required_pr_status():
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    for name in ("ruff", "actionlint", "workflow-security", "source-scan", "manifest"):
        assert jobs[name]["needs"] == "admission"
        condition = jobs[name]["if"]
        assert "needs.admission.outputs.state == 'run'" in condition
        assert "needs.admission.outputs.scope == 'full'" in condition
        assert ("needs.admission.outputs.scope == 'trivy-only'" in condition) == (name == "source-scan")
    assert "admission" in jobs["required"]["needs"] and jobs["required"]["if"] == "always()"
    assert jobs["admission"]["permissions"] == {"contents": "read", "pull-requests": "read"}
    checkout = next(step for step in jobs["admission"]["steps"] if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0
    assert set(jobs["admission"]["outputs"]) == {"state", "scope", "evidence"}
    assert "admission" in jobs["wheels"]["needs"] and "scope == 'full'" in jobs["wheels"]["if"]
    for name in ("frontend", "container"):
        assert set(jobs[name]["needs"]) == {"ruff", "actionlint", "manifest", "source-scan", "workflow-security"}
    assert jobs["python"]["needs"] == "wheels"
    for step in jobs["required"]["steps"]:
        if "toolkit" in step.get("name", ""):
            assert "needs.admission.outputs.scope == 'full'" in step["if"]


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
@pytest.mark.parametrize("change", ["ignore", "mixed", "delete", "rename", "empty"])
def test_ci_selection_compares_complete_git_range(tmp_path, monkeypatch, object_format, change):
    def git(*args):
        return subprocess.run(
            ["git", "-c", "user.name=CI Test", "-c", "user.email=ci-test@example.invalid", *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    git("init", f"--object-format={object_format}")
    (tmp_path / ".trivyignore").write_text("# initial\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("initial\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "Initial")
    base = git("rev-parse", "HEAD")
    if change in ("ignore", "mixed"):
        (tmp_path / ".trivyignore").write_text("# changed\n", encoding="utf-8")
    elif change == "delete":
        (tmp_path / ".trivyignore").unlink()
    elif change == "rename":
        (tmp_path / "app.py").rename(tmp_path / "renamed.py")
    if change != "empty":
        git("add", "-A")
        git("commit", "-m", "Policy change")
    if change == "mixed":
        (tmp_path / "app.py").write_text("second commit\n", encoding="utf-8")
        git("add", "app.py")
        git("commit", "-m", "Application change")
    head = git("rev-parse", "HEAD")
    monkeypatch.chdir(tmp_path)
    expected = "trivy-only" if change in ("ignore", "delete") else "full"
    for event, payload in (
        ("push", {"before": base, "after": head}),
        ("pull_request", {"pull_request": {"base": {"sha": base}, "head": {"sha": head}}}),
    ):
        scope, evidence = admission.selection(event, head, payload)
        assert scope == expected
        outputs = {"scope": scope, "evidence": evidence}
        assert admission.validate_selection(outputs, event, head) == expected
    assert admission.selection("push", head, {"before": "0" * len(head), "after": head})[0] == "full"
    with pytest.raises(subprocess.CalledProcessError):
        admission.selection("push", head, {"before": "f" * len(head), "after": head})
    (tmp_path / ".git/shallow").write_text(head + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="complete Git history"):
        admission.selection("push", head, {"before": base, "after": head})


@pytest.mark.parametrize(
    "payload", [{}, {"before": "--all", "after": "a" * 64}, {"before": "b" * 64, "after": "c" * 64}]
)
def test_ci_selection_invalid_comparison_fails_without_outputs(tmp_path, monkeypatch, payload):
    monkeypatch.setenv("CI_TOOLKIT_PHASE", "bootstrap")
    monkeypatch.setattr(admission, "print_header", lambda *_args: None)
    monkeypatch.setattr(admission, "git", lambda *_args: ("a" * 64 + "\n").encode())
    event_file = tmp_path / "event.json"
    event_file.write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "outputs"
    for key, value in {
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_SHA": "a" * 64,
        "GITHUB_REPOSITORY": "owner/fetchly",
        "GITHUB_EVENT_PATH": str(event_file),
        "GITHUB_OUTPUT": str(output),
    }.items():
        monkeypatch.setenv(key, value)
    assert admission.main(["admit"]) == 1
    assert not output.exists()


@pytest.mark.parametrize("event", ["workflow_dispatch", "workflow_call"])
def test_ci_selection_manual_and_reusable_runs_keep_full_coverage(event, monkeypatch):
    monkeypatch.setattr(admission, "git", lambda *_args: ("a" * 64 + "\n").encode())
    scope, evidence = admission.selection(event, "a" * 64, {})
    assert admission.validate_selection({"scope": scope, "evidence": evidence}, event, "a" * 64) == "full"
    scope, evidence = admission.selection("push", "a" * 64, {}, ref="refs/tags/v2.0.0")
    assert admission.validate_selection({"scope": scope, "evidence": evidence}, "push", "a" * 64) == "full"


@pytest.mark.parametrize("event", ["push", "pull_request"])
def test_ci_trivy_only_aggregate_needs_no_toolkit_and_rejects_every_wrong_job_result(event, monkeypatch):
    monkeypatch.setenv("CI_TOOLKIT_PHASE", "bootstrap")
    original = importlib.import_module("builtins").__import__

    def without_toolkit(name, *args, **kwargs):
        if name == "gillbates_ci_toolkit":
            pytest.fail("Security-only aggregate attempted to import the wheel toolkit")
        return original(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", without_toolkit)
    results = {name: {"result": "success" if name == "source-scan" else "skipped"} for name in admission.REQUIRED_JOBS}
    results["admission"] = {"result": "success", "outputs": selection_outputs("trivy-only", event=event)}
    admission.required(json.dumps(results), event, "refs/heads/main", "a" * 64)
    if event == "push":
        with pytest.raises(ValueError, match="does not prove"):
            admission.required(json.dumps(results), event, "refs/tags/v2.0.0", "a" * 64)
    for name in admission.REQUIRED_JOBS:
        expected = results[name]["result"]
        for wrong in ("success", "skipped", "failure", "cancelled", None, "running"):
            if wrong != expected:
                results[name]["result"] = wrong
                with pytest.raises(ValueError, match=name):
                    admission.required(json.dumps(results), event, "refs/heads/main", "a" * 64)
        results[name]["result"] = expected
    del results["python"]
    with pytest.raises(ValueError, match="complete required job set"):
        admission.required(json.dumps(results), event, "refs/heads/main", "a" * 64)


@pytest.mark.parametrize(
    "defect",
    ["missing", "malformed", "foreign-sha", "mixed", "empty", "zero-base", "same-base", "version", "missing-scope"],
)
def test_ci_trivy_only_aggregate_rejects_missing_or_invalid_selection_evidence(defect, monkeypatch):
    monkeypatch.setenv("CI_TOOLKIT_PHASE", "bootstrap")
    outputs = selection_outputs("trivy-only")
    evidence = json.loads(outputs["evidence"])
    changes = {
        "foreign-sha": {"sha": "c" * 64},
        "mixed": {"paths": [".trivyignore", "app.py"]},
        "empty": {"paths": []},
        "zero-base": {"base": "0" * 64},
        "same-base": {"base": "a" * 64},
        "version": {"version": True},
    }
    evidence.update(changes.get(defect, {}))
    outputs["evidence"] = json.dumps(evidence)
    if defect == "missing":
        del outputs["evidence"]
    elif defect == "malformed":
        outputs["evidence"] = "not-json"
    elif defect == "missing-scope":
        del outputs["scope"]
    results = {name: {"result": "skipped"} for name in admission.REQUIRED_JOBS}
    results["source-scan"]["result"] = "success"
    results["admission"] = {"result": "success", "outputs": outputs}
    with pytest.raises(ValueError):
        admission.required(json.dumps(results), "push", "refs/heads/main", "a" * 64)


def test_essentia_check_rejects_missing_files_and_pinned_revisions(tmp_path):
    (tmp_path / "docker").mkdir()
    (tmp_path / "tools").mkdir()
    for name in ("docker/essentia_check.py", "docker/build-essentia.sh", "docker/Dockerfile", "tools/docker-build.sh"):
        (tmp_path / name).write_text("", encoding="utf-8")
    essentia.check(tmp_path)
    (tmp_path / "docker/Dockerfile").write_text("ESSENTIA_REF=" + "a" * 40, encoding="utf-8")
    with pytest.raises(ValueError, match="not be pinned"):
        essentia.check(tmp_path)
    (tmp_path / "docker/Dockerfile").unlink()
    with pytest.raises(OSError):
        essentia.check(tmp_path)


def test_documentation_input_rejects_checkout_local_build_directory(tmp_path):
    with pytest.raises(ValueError, match="outside checkout"):
        docs_input.prepare(tmp_path, tmp_path)


def test_ui_summary_retains_skip_engine_failure_and_no_log_evidence():
    text = "PASS view\nSKIP login\nEngine unavailable: webkit\nFAIL view hard: ```\nTotals: 3\n"
    result = ui_summary.summary(text, "chromium,webkit")
    assert "SKIP is not a pass" in result and "SKIP login" in result
    assert "### Engines that did not run" in result and "### Failures" in result
    assert result.count("```") == 6
    assert "No audit log" in ui_summary.summary("", "chromium")


@pytest.mark.parametrize("profile, extras", [("ci", ["--extra", "dev"]), ("web", [])])
def test_dependency_adapter_preserves_frozen_export_wheel_wrapper_and_tool_exit(tmp_path, profile, extras):
    tools = tmp_path / "bin"
    tools.mkdir()
    calls = tmp_path / "calls"
    for name in ("uv", "python", "pip"):
        tool = tools / name
        tool.write_text(
            '#!/usr/bin/env bash\nprintf "%s\\n" "$0 $*" >> "$CALLS"\n'
            'if [[ "$0" == */uv ]]; then printf "fastapi==1\\ngillbates-x==1\\n"; fi\n'
            'if [[ "$0" == */python && "$1" == */private_wheel_consumer.py ]]; then printf "wheel.whl\\n"; fi\n'
            'if [[ "$0" == */pip && "$1" == check ]]; then exit 7; fi\n',
            encoding="utf-8",
        )
        tool.chmod(0o700)
    env = {
        **os.environ,
        "PATH": f"{tools}:{os.environ['PATH']}",
        "CALLS": str(calls),
        "RUNNER_TEMP": str(tmp_path),
        "ARTIFACT_DIR": str(tmp_path / "artifact"),
        "INSTALL_PROFILE": profile,
    }
    # The helper is sourced from the real checkout; only external installation tools are simulated.
    result = subprocess.run(
        ["bash", str(ROOT / ".github/scripts/ci-install-dependencies.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 7
    recorded = calls.read_text(encoding="utf-8")
    assert "--frozen" in recorded and "private_wheel_consumer.py --lock uv.lock verify" in recorded
    assert "--require-hashes --only-binary :all: --no-deps" in recorded
    assert all(value in recorded for value in extras)
    if profile == "web":
        assert "--extra dev" not in recorded


@pytest.mark.parametrize("status, expected", [("200", 0), ("303", 0), ("503", 1)])
def test_ui_start_adapter_waits_for_serving_status_without_starting_real_application(tmp_path, status, expected):
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, body in (
        ("python", "printf 'generated-test-key\\n'"),
        ("nohup", "exit 0"),
        ("sleep", "exit 0"),
        ("curl", f"printf '{status}'"),
    ):
        tool = tools / name
        tool.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
        tool.chmod(0o700)
    env = {
        **os.environ,
        "PATH": f"{tools}:{os.environ['PATH']}",
        "AUDIT_OUTPUT_DIR": str(tmp_path / "output"),
        "DATA_DIR": str(tmp_path / "data"),
        "SERVER_LOG": str(tmp_path / "server.log"),
    }
    result = subprocess.run(
        ["bash", str(ROOT / ".github/scripts/ui-start-application.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == expected
    assert result.stderr.startswith("Script: ui-start-application.sh\n")
    assert result.stdout == "::add-mask::generated-test-key\n"
    assert ("application is up" if expected == 0 else "did not become reachable within 60s") in result.stderr


def test_browser_adapter_uses_argument_array_and_preserves_failed_tool_exit(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    tool = tools / "npm"
    calls = tmp_path / "calls"
    tool.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "$CALLS"\nexit 7\n', encoding="utf-8")
    tool.chmod(0o700)
    env = {
        **os.environ,
        "PATH": f"{tools}:{os.environ['PATH']}",
        "CALLS": str(calls),
        "UI_LINT_BROWSERS": "chromium,webkit",
    }
    result = subprocess.run(
        ["bash", str(ROOT / ".github/scripts/ui-install-browsers.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 7
    assert calls.read_text(encoding="utf-8").splitlines() == [
        "--prefix",
        "tools/ui-lint",
        "exec",
        "--",
        "playwright",
        "install",
        "--with-deps",
        "chromium",
        "webkit",
    ]
    assert result.stderr.startswith("Script: ui-install-browsers.sh\n")
    env["UI_LINT_BROWSERS"] = "chromium;exit 0"
    calls.unlink()
    result = subprocess.run(
        ["bash", str(ROOT / ".github/scripts/ui-install-browsers.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1 and not calls.exists()


def test_strict_docs_adapter_uses_isolated_directory_and_preserves_tool_failure(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    work = tmp_path / "docs-build"
    work.mkdir()
    calls = tmp_path / "calls"
    tool = tools / "zensical"
    tool.write_text(
        '#!/usr/bin/env bash\nprintf "%s\\n" "$PWD" "$@" > "$CALLS"\n'
        'printf "::error::untrusted diagnostic\\n"\nexit 7\n',
        encoding="utf-8",
    )
    tool.chmod(0o700)
    env = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}", "CALLS": str(calls), "RUNNER_TEMP": str(tmp_path)}
    result = subprocess.run(
        ["bash", str(ROOT / ".github/scripts/docs-build.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 7 and result.stdout == ""
    assert calls.read_text(encoding="utf-8").splitlines() == [
        str(work),
        "build",
        "--config-file",
        "zensical.toml",
        "--strict",
        "--clean",
    ]
    assert result.stderr.startswith("Script: docs-build.sh\n")
    assert ": :error::untrusted diagnostic" in result.stderr
