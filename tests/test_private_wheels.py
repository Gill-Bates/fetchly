#!/usr/bin/env python3
#
# tests/test_private_wheels.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""tools/private_wheels.py ties the private wheels to uv.lock; the Dockerfiles share one Python base."""

import importlib.util
import re
import shlex
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from docker import check_private_imports

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("private_wheels", ROOT / "tools" / "private_wheels.py")
assert _spec is not None and _spec.loader is not None
private_wheels = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(private_wheels)

GIT = "https://github.com/Gill-Bates/python-libraries.git"
PREFIX = "gillbates-"
LOCK = f"""
[[package]]
name = "gillbates-demo"
version = "1.2.3"
source = {{ git = "{GIT}?subdirectory=packages%2Fdemo&rev=gillbates-demo-v1.2.3#abc123" }}

[[package]]
name = "other"
version = "9"
source = {{ registry = "https://pypi.org/simple" }}
"""
WHEEL = "gillbates_demo-1.2.3-cp314-cp314-linux_x86_64.whl"
SOURCES_FORM = '[tool.uv.sources]\ngillbates-demo = { git = "x", rev = "gillbates-demo-v1.2.3" }\n'
DIRECT_FORM = (
    '[project]\ndependencies = ["gillbates-demo @ git+https://github.com/Gill-Bates/python-libraries.git'
    '@gillbates-demo-v1.2.3#subdirectory=packages/demo", "other==9"]\n'
)


def _project(tmp_path: Path, pyproject: str) -> tuple[Path, Path]:
    lock = tmp_path / "uv.lock"
    lock.write_text(LOCK, encoding="utf-8")
    manifest = tmp_path / "pyproject.toml"
    manifest.write_text(pyproject, encoding="utf-8")
    return lock, manifest


def _wheel(path: Path, name: str = "gillbates-demo", version: str = "1.2.3") -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            f"{name.replace('-', '_')}-{version}.dist-info/METADATA", f"Name: {name}\nVersion: {version}\n"
        )


def _sealed(tmp_path: Path, *names: str) -> Path:
    root = tmp_path / "artifact"
    (root / "wheels").mkdir(parents=True)
    for name in names:
        _wheel(root / "wheels" / name, version=name.split("-")[1])
    (root / "checker").mkdir()
    for name in private_wheels.CHECKER_FILES:
        (root / "checker" / name).write_text(f"# {name}\n")
    private_wheels.seal(root)
    return root


WHEEL_CASES = [
    ([WHEEL], None),
    ([], "missing wheel"),
    (["gillbates_demo-1.2.2-cp314-cp314-linux_x86_64.whl"], "locks 1.2.3"),
    ([WHEEL, "gillbates_extra-1.0-cp314-cp314-linux_x86_64.whl"], "not in uv.lock"),
]


@pytest.mark.parametrize(("names", "message"), WHEEL_CASES)
def test_verify_and_wheels_accept_exactly_the_locked_wheels(tmp_path, names, message):
    lock, _ = _project(tmp_path, SOURCES_FORM)
    if names:
        root = _sealed(tmp_path, *names)
    else:
        root = _sealed(tmp_path, WHEEL)
        (root / "wheels" / WHEEL).unlink()
        private_wheels.seal(root)
    if message is None:
        assert len(private_wheels.verify(root, lock, PREFIX)) == 1
        assert len(private_wheels.wheels(root / "wheels", lock, PREFIX)) == 1
    else:
        with pytest.raises(ValueError, match=message):
            private_wheels.verify(root, lock, PREFIX)
        with pytest.raises(ValueError, match=message):
            private_wheels.wheels(root / "wheels", lock, PREFIX)


def test_wheels_rejects_a_non_wheel_entry_and_a_wheel_link(tmp_path):
    lock, _ = _project(tmp_path, SOURCES_FORM)
    root = _sealed(tmp_path, WHEEL)
    (root / "wheels" / "SHA256SUMS").write_text("x")
    with pytest.raises(ValueError, match="unexpected entry SHA256SUMS"):
        private_wheels.wheels(root / "wheels", lock, PREFIX)
    (root / "wheels" / "SHA256SUMS").unlink()
    (root / "wheels" / "gillbates_demo-1.2.3-cp314-cp314-linux_aarch64.whl").symlink_to(root / "wheels" / WHEEL)
    with pytest.raises(ValueError, match="unexpected entry"):
        private_wheels.wheels(root / "wheels", lock, PREFIX)


def test_a_linked_wheel_is_reported_and_never_opened(tmp_path, monkeypatch):
    lock, _ = _project(tmp_path, SOURCES_FORM)
    root = _sealed(tmp_path, WHEEL)
    link = root / "wheels" / "gillbates_demo-1.2.3-cp314-cp314-linux_aarch64.whl"
    link.symlink_to(root / "wheels" / WHEEL)
    opened = []
    original = private_wheels._wheel_metadata
    monkeypatch.setattr(private_wheels, "_wheel_metadata", lambda path: opened.append(path.name) or original(path))
    with pytest.raises(ValueError, match="unexpected entry"):
        private_wheels.wheels(root / "wheels", lock, PREFIX)
    assert opened == [WHEEL]


def _native_site(tmp_path: Path, *modules: str) -> Path:
    site = tmp_path / "native"
    for module in modules:
        path = site / (module.replace(".", "/") + ".cpython-314-x86_64-linux-gnu.so")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
    return site


def test_native_modules_are_derived_from_the_so_files_including_submodules(tmp_path):
    site = _native_site(tmp_path, "gillbates_demo._core", "gillbates_demo.sub.fast", "other_pkg.skip")
    assert private_wheels.native_modules(site, PREFIX) == ["gillbates_demo._core", "gillbates_demo.sub.fast"]


def test_imports_fails_when_no_native_module_exists(tmp_path):
    with pytest.raises(ValueError, match="no compiled gillbates-"):
        private_wheels.imports(_native_site(tmp_path, "other_pkg.skip"), PREFIX)


def test_imports_fails_when_a_native_module_does_not_load(tmp_path, monkeypatch):
    site = _native_site(tmp_path, "gillbates_demo._core", "gillbates_demo.sub.fast")
    seen = []

    def fake_import(name):
        seen.append(name)
        if name.endswith("fast"):
            raise ImportError("undefined symbol")

    monkeypatch.setattr(private_wheels.importlib, "import_module", fake_import)
    with pytest.raises(ValueError, match=re.escape("gillbates_demo.sub.fast: ImportError: undefined symbol")):
        private_wheels.imports(site, PREFIX)
    assert seen == ["gillbates_demo._core", "gillbates_demo.sub.fast"]


def test_fetchly_native_smoke_excludes_only_unused_auth_modules(tmp_path, monkeypatch, capsys):
    required = [
        "gillbates_auth_toolkit.honeypot",
        "gillbates_auth_toolkit.login_code",
        "gillbates_auth_toolkit.login_code_mail_helper",
        "gillbates_auth_toolkit.passkey_data",
        "gillbates_auth_toolkit.passkeys_helper",
        "gillbates_auth_toolkit.relying_party",
        "gillbates_demo._core",
    ]
    optional = {"gillbates_auth_toolkit.login_code_mail", "gillbates_auth_toolkit.passkeys"}
    site = _native_site(tmp_path, *required, *optional)
    seen = []

    def fake_import(name):
        seen.append(name)
        if name in optional:
            raise ModuleNotFoundError("unused extra is not installed")

    monkeypatch.setattr(check_private_imports.importlib, "import_module", fake_import)
    assert check_private_imports.main([str(site)]) == 0
    assert seen == required
    output = capsys.readouterr()
    assert output.out.splitlines() == required
    assert not output.err


@pytest.mark.parametrize("error", [ModuleNotFoundError("missing dependency"), ImportError("undefined symbol")])
def test_fetchly_native_smoke_fails_for_a_required_module(tmp_path, monkeypatch, capsys, error):
    site = _native_site(tmp_path, "gillbates_auth_toolkit.passkey_data")
    seen = []

    def fake_import(name):
        seen.append(name)
        raise error

    monkeypatch.setattr(check_private_imports.importlib, "import_module", fake_import)
    assert check_private_imports.main([str(site)]) == 1
    assert seen == ["gillbates_auth_toolkit.passkey_data"]
    output = capsys.readouterr()
    assert str(error) in output.err
    assert not output.out


def test_fetchly_native_smoke_does_not_suppress_unexpected_failures(tmp_path, monkeypatch):
    site = _native_site(tmp_path, "gillbates_demo._core")

    def fake_import(_name):
        raise RuntimeError("native initialization failed")

    monkeypatch.setattr(check_private_imports.importlib, "import_module", fake_import)
    with pytest.raises(RuntimeError, match="native initialization failed"):
        check_private_imports.main([str(site)])


@pytest.mark.parametrize(
    "modules",
    [
        (),
        ("other_pkg.skip",),
        ("gillbates_auth_toolkit.login_code_mail", "gillbates_auth_toolkit.passkeys"),
    ],
)
def test_fetchly_native_smoke_fails_when_no_required_native_module_exists(tmp_path, monkeypatch, capsys, modules):
    seen = []
    monkeypatch.setattr(check_private_imports.importlib, "import_module", seen.append)
    assert check_private_imports.main([str(_native_site(tmp_path, *modules))]) == 1
    assert seen == []
    output = capsys.readouterr()
    assert "no compiled gillbates-* module to check" in output.err
    assert not output.out


def test_an_empty_locked_set_fails_verify_and_expected(tmp_path):
    lock = tmp_path / "uv.lock"
    lock.write_text('[[package]]\nname = "other"\nversion = "1"\n', encoding="utf-8")
    root = _sealed(tmp_path, WHEEL)
    with pytest.raises(ValueError, match="holds no gillbates-"):
        private_wheels.verify(root, lock, PREFIX)
    with pytest.raises(ValueError, match="holds no gillbates-"):
        private_wheels.expected_distributions(lock, PREFIX)


def test_verify_fails_when_the_wheel_metadata_names_another_package_or_version(tmp_path):
    lock, _ = _project(tmp_path, SOURCES_FORM)
    root = _sealed(tmp_path, WHEEL)
    wheel = root / "wheels" / WHEEL
    for kwargs, message in (
        ({"name": "gillbates-other"}, "declares gillbates-other"),
        ({"version": "9.9.9"}, "declares gillbates-demo 9.9.9"),
    ):
        _wheel(wheel, **kwargs)
        private_wheels.seal(root)
        with pytest.raises(ValueError, match=message):
            private_wheels.verify(root, lock, PREFIX)
    wheel.write_bytes(b"")
    private_wheels.seal(root)
    with pytest.raises(ValueError, match="no readable METADATA"):
        private_wheels.verify(root, lock, PREFIX)


def test_verify_lists_files_outside_the_wheel_directory(tmp_path):
    lock, _ = _project(tmp_path, SOURCES_FORM)
    root = _sealed(tmp_path, WHEEL)
    (root / "extra").mkdir()
    (root / "extra" / "rules.py").write_text("x")
    with pytest.raises(ValueError, match=re.escape("extra/rules.py is not listed")):
        private_wheels.verify(root, lock, PREFIX)
    private_wheels.seal(root)
    assert len(private_wheels.verify(root, lock, PREFIX)) == 1
    (root / "extra" / "rules.py").write_text("changed")
    with pytest.raises(ValueError, match=re.escape("extra/rules.py does not match")):
        private_wheels.verify(root, lock, PREFIX)


def test_only_the_root_hash_list_is_exempt_and_the_other_failures_are_found(tmp_path):
    lock, _ = _project(tmp_path, SOURCES_FORM)
    root = _sealed(tmp_path, WHEEL)
    (root / "wheels" / "extra.txt").write_text("x")
    with pytest.raises(ValueError, match=re.escape("wheels/extra.txt is not listed")):
        private_wheels.verify(root, lock, PREFIX)
    (root / "wheels" / "extra.txt").unlink()
    (root / "extra").mkdir()
    (root / "extra" / "SHA256SUMS").write_text("x")
    with pytest.raises(ValueError, match="extra/SHA256SUMS is not listed"):
        private_wheels.verify(root, lock, PREFIX)
    (root / "extra" / "SHA256SUMS").unlink()
    (root / "wheels" / WHEEL).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="does not match its hash"):
        private_wheels.verify(root, lock, PREFIX)
    (root / "wheels" / WHEEL).unlink()
    with pytest.raises(ValueError, match="listed but missing"):
        private_wheels.verify(root, lock, PREFIX)
    (root / "SHA256SUMS").unlink()
    with pytest.raises(ValueError, match="SHA256SUMS is missing"):
        private_wheels.verify(root, lock, PREFIX)


@pytest.mark.parametrize("name", ["/etc/passwd", "../x", "wheels/../x", "a//b", "./x"])
def test_hash_list_paths_must_be_relative_and_clean(tmp_path, name):
    root = _sealed(tmp_path, WHEEL)
    (root / "SHA256SUMS").write_text(f"{'0' * 64}  {name}\n")
    assert any("malformed" in problem for problem in private_wheels.check_hash_list(root))


def test_links_are_findings_and_are_not_followed(tmp_path):
    lock, _ = _project(tmp_path, SOURCES_FORM)
    root = _sealed(tmp_path, WHEEL)
    (tmp_path / "outside").write_text("secret")
    (root / "wheels" / "link").symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError, match="link is a link"):
        private_wheels.verify(root, lock, PREFIX)
    with pytest.raises(ValueError, match="link is a link"):
        private_wheels.seal(root)


def test_expected_lists_the_locked_distributions_for_the_shared_checker(tmp_path):
    lock, _ = _project(tmp_path, SOURCES_FORM)
    assert private_wheels.expected_distributions(lock, PREFIX) == ["gillbates-demo==1.2.3"]


@pytest.mark.parametrize("name", ["check_private_packages.py", "cython_packages.py"])
def test_verify_fails_for_a_missing_or_altered_checker_file(tmp_path, name):
    lock, _ = _project(tmp_path, SOURCES_FORM)
    root = _sealed(tmp_path, WHEEL)
    checker = root / "checker" / name
    checker.write_text("altered")
    with pytest.raises(ValueError, match=f"checker/{name} does not match its hash"):
        private_wheels.verify(root, lock, PREFIX)
    checker.unlink()
    private_wheels.seal(root)
    with pytest.raises(ValueError, match=f"checker/{name} is missing"):
        private_wheels.verify(root, lock, PREFIX)


def test_several_locks_form_one_set_and_must_agree(tmp_path, capsys):
    first, _ = _project(tmp_path, SOURCES_FORM)
    second = tmp_path / "second.lock"
    second.write_text(LOCK + LOCK.replace("demo", "extra"), encoding="utf-8")
    extra = WHEEL.replace("demo", "extra")
    root = _sealed(tmp_path, WHEEL)
    _wheel(root / "wheels" / extra, name="gillbates-extra")
    private_wheels.seal(root)
    command = ["--lock", str(first), "--lock", str(second), "verify", str(root)]
    assert private_wheels.main(command) == 0
    assert [Path(line).name for line in capsys.readouterr().out.splitlines()] == [WHEEL, extra]
    assert private_wheels.main(["--lock", str(first), "verify", str(root)]) == 1
    assert "gillbates-extra is not in uv.lock" in capsys.readouterr().err
    second.write_text(LOCK.replace("abc123", "def456"), encoding="utf-8")
    assert private_wheels.main(command) == 1
    assert "disagree on gillbates-demo" in capsys.readouterr().err


def test_the_repository_lock_and_manifest_agree():
    assert private_wheels.requirements(ROOT / "uv.lock", ROOT / "pyproject.toml", PREFIX)


def test_both_dockerfiles_use_the_same_python_base_pinned_by_digest():
    pattern = re.compile(r"^ARG PYTHON_BASE=(\S+@sha256:[0-9a-f]{64})$", re.MULTILINE)
    runtime = pattern.search((ROOT / "docker/Dockerfile").read_text(encoding="utf-8"))
    builder = pattern.search((ROOT / "docker/Dockerfile.wheels").read_text(encoding="utf-8"))
    assert runtime and builder and runtime[1] == builder[1]


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_the_shared_checker_commit_is_pinned_once_as_a_full_commit():
    pins = re.findall(r"^ARG SHARED_CHECKER_COMMIT=([0-9a-f]{40})$", _text("docker/Dockerfile.wheels"), re.MULTILINE)
    assert len(pins) == 1
    assert pins[0] not in _text("docker/Dockerfile") and pins[0] not in _text(".github/workflows/docker-build.yml")


def test_the_image_build_context_is_only_the_wheels_directory():
    allowed = {'"wheels=${WHEELS_DIR}"', '"wheels=${artifact}/wheels"', '"wheels=${ARTIFACT_DIR}/wheels"'}
    workflow = _text(".github/workflows/docker-build.yml")
    assert "bash .github/scripts/release-build-image.sh" in workflow
    for path in (".github/scripts/release-build-image.sh", "setup.conf", "tools/docker-build.sh"):
        contexts = re.findall(r"--build-context\s+(\S+)", _text(path))
        assert contexts and set(contexts) <= allowed, path
    assert "--build-context" not in workflow
    assert "WHEELS_DIR: ${{ runner.temp }}/wheel-artifact/wheels" in workflow


def test_runtime_import_smoke_checks_installed_wheels_not_ci_artifacts(tmp_path):
    dockerfile = _text("docker/Dockerfile")
    smoke = next(
        line.strip().removesuffix("; \\") for line in dockerfile.splitlines() if "importlib.import_module" in line
    )
    command = shlex.split(smoke)
    installed = "/tmp/libs-wheels/gillbates_demo-1.2.3-cp314-cp314-linux_x86_64.whl"
    module = tmp_path / "gillbates_demo.py"
    module.write_text("", encoding="utf-8")
    prelude = (
        "from pathlib import Path; "
        f"Path.glob = lambda self, pattern: [Path({installed!r}), "
        "Path('/tmp/libs-wheels/gillbates_ci_toolkit-0.1.0-cp314-cp314-linux_x86_64.whl')]; "
    )
    arguments = [installed] if command[3:] == ["${libs_wheels[@]}"] else []
    invocation = [sys.executable, "-c", prelude + command[2], *arguments]
    result = subprocess.run(invocation, cwd=tmp_path, capture_output=True, text=True, timeout=10, check=False)
    assert result.returncode == 0, result.stderr

    module.unlink()
    result = subprocess.run(invocation, cwd=tmp_path, capture_output=True, text=True, timeout=10, check=False)
    assert result.returncode != 0
    assert "No module named 'gillbates_demo'" in result.stderr
