#!/usr/bin/env python3
#
# tests/test_version_source.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""pyproject.toml is the single source of truth for the release version.

A regression that reintroduced a second version file, or fell back to "dev",
would ship mislabelled images.
"""

import io
import os
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import gillbates_github_release_checker as release_checker
from packaging.requirements import Requirement
from packaging.version import Version

from app.utils import banner
from app.utils import version as version_module

PROJECT_ROOT = Path(__file__).resolve().parents[1]


_PRERELEASE_PIN_EXCEPTIONS = {"essentia"}


def _extras() -> dict:
    return _pyproject()["project"]["optional-dependencies"]


def _pyproject() -> dict:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)


class VersionSourceTests(unittest.TestCase):
    def test_startup_banner_prints_a_newer_release_notice(self) -> None:
        result = release_checker.ReleaseStatus(
            release_checker.ReleaseState.NEWER, "Gill-Bates/fetchly", "2.0.0", "2.0.1"
        )
        output = io.StringIO()
        with (
            mock.patch.object(banner, "VERSION", "2.0.0"),
            mock.patch.object(release_checker, "release_status", return_value=result) as check,
            redirect_stdout(output),
        ):
            banner.print_banner()
        self.assertEqual(check.call_args.args, ("2.0.0", "Gill-Bates/fetchly"))
        self.assertIn("A new version is available: v2.0.1", output.getvalue())
        self.assertIn("running: v2.0.0", output.getvalue())

    def test_failed_release_lookup_keeps_the_banner_without_a_false_success_notice(self) -> None:
        output = io.StringIO()
        result = release_checker.ReleaseStatus(release_checker.ReleaseState.FAILED, "Gill-Bates/fetchly", "2.0.0")
        with mock.patch.object(release_checker, "release_status", return_value=result), redirect_stdout(output):
            banner.print_banner()
        self.assertIn("Multi-platform video downloader", output.getvalue())
        self.assertNotIn("Your version is up to date", output.getvalue())
        self.assertNotIn("A new version is available", output.getvalue())

    def test_get_version_matches_pyproject(self) -> None:
        version_module.get_version.cache_clear()
        self.assertEqual(version_module.get_version(), _pyproject()["project"]["version"])

    def test_version_is_release_shaped(self) -> None:
        # Same grammar the release workflow enforces before it moves 'latest'.
        version = _pyproject()["project"]["version"]
        self.assertRegex(version, r"^\d+\.\d+(\.\d+)?(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$")

    def test_container_build_generates_build_info_without_a_context_file(self) -> None:
        dockerfile = (PROJECT_ROOT / "docker" / "Dockerfile").read_text(encoding="utf-8")
        dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")

        self.assertIn("BUILD_INFO", dockerignore.splitlines())
        self.assertIn("RUN printf '%s\\n' \"${VCS_REF}\" > /app/BUILD_INFO", dockerfile)
        self.assertNotIn("COPY pyproject.toml BUILD_INFO", dockerfile)

    def test_the_replaced_files_are_gone(self) -> None:
        # constraints.txt is generated per release by the Docker workflow and
        # handed to both architecture builds; a committed copy would pin the
        # images to a stale resolution.
        for stale in (
            "VERSION",
            "requirements.txt",
            "docs/requirements-docs.txt",
            "constraints.txt",
        ):
            with self.subTest(stale=stale):
                self.assertFalse(
                    (PROJECT_ROOT / stale).exists(),
                    f"{stale} is back; pyproject.toml must stay the only manifest",
                )

    def test_docs_extra_carries_the_zensical_toolchain(self) -> None:
        names = {Requirement(req).name for req in _extras()["docs"]}
        self.assertIn("zensical", names)
        self.assertFalse([name for name in names if name.startswith("mkdocs")])

    def test_dev_extra_carries_the_lint_and_test_toolchain(self) -> None:
        names = {Requirement(req).name for req in _extras()["dev"]}
        self.assertIn("pytest", names)
        self.assertIn("ruff", names)

    def test_every_direct_dependency_is_pinned_exactly(self) -> None:
        # pyproject.toml is the only source of permanent Python versions: a range
        # would let two builds of one release differ. gillbates-* are pinned by
        # release tag, checked separately.
        requirements = [
            *_pyproject()["project"]["dependencies"],
            *_extras()["dev"],
            *_extras()["docs"],
            *[raw for group in _pyproject().get("dependency-groups", {}).values() for raw in group],
        ]
        for raw in requirements:
            requirement = Requirement(raw)
            if requirement.name.startswith("gillbates-"):
                continue
            with self.subTest(dependency=raw):
                self.assertEqual(
                    [spec.operator for spec in requirement.specifier],
                    ["=="],
                    "pin with a single '==' (no range, no wildcard)",
                )
                version = Version(next(iter(requirement.specifier)).version)
                if requirement.name in _PRERELEASE_PIN_EXCEPTIONS:
                    continue
                self.assertFalse(version.is_prerelease or version.is_devrelease, "pin a stable release")

    def test_prerelease_pin_exception_is_limited_to_essentia(self) -> None:
        # Upstream publishes only pre-release wheels, x86_64 only; the Docker build
        # compiles upstream master and drops this line, so the pin serves other installs.
        self.assertEqual(_PRERELEASE_PIN_EXCEPTIONS, {"essentia"})
        requirements = [Requirement(r) for r in _pyproject()["project"]["dependencies"]]
        essentia = [r for r in requirements if r.name == "essentia"]
        self.assertEqual(len(essentia), 1)
        self.assertTrue(Version(next(iter(essentia[0].specifier)).version).is_prerelease)

    def test_private_gillbates_packages_are_pinned_to_a_git_tag(self) -> None:
        # A tag reference is the pin for these packages; the release resolution drops their
        # resolved commit from constraints.txt, so a branch reference would float unnoticed.
        direct = [r for r in _pyproject()["project"]["dependencies"] if Requirement(r).name.startswith("gillbates-")]
        self.assertEqual(len(direct), 10)
        for requirement in direct:
            with self.subTest(dependency=requirement):
                name = Requirement(requirement).name
                package = name.removeprefix("gillbates-")
                self.assertRegex(
                    requirement,
                    rf"^{name} @ git\+https://github\.com/Gill-Bates/python-libraries\.git"
                    rf"@{name}-v\d+\.\d+\.\d+#subdirectory=packages/{package}$",
                )

    def test_ci_toolkit_has_only_the_approved_ci_only_commit_exception(self) -> None:
        project = _pyproject()
        expected = (
            "gillbates-ci-toolkit @ git+https://github.com/Gill-Bates/python-libraries.git"
            "@59d79eb1bb9bfa3db8da5821d25f954505b826ee#subdirectory=packages/ci-toolkit"
        )
        self.assertEqual(project["dependency-groups"]["ci"], [expected])
        self.assertFalse(
            any(Requirement(raw).name == "gillbates-ci-toolkit" for raw in project["project"]["dependencies"])
        )
        self.assertFalse(
            any(Requirement(raw).name == "gillbates-ci-toolkit" for group in _extras().values() for raw in group)
        )

    def test_torch_packages_are_bound_to_the_cpu_index(self) -> None:
        # The CPU wheel index is not a torch-only host: it also serves jinja2,
        # numpy, sympy, filelock, fsspec and setuptools. As a plain extra index
        # it would be searched for every name in a resolution and could pin a
        # version PyPI does not carry, while the image installs those from PyPI.
        # `explicit` plus a source binding is what keeps it to the two packages
        # docker/Dockerfile installs from it.
        uv = _pyproject()["tool"]["uv"]
        self.assertNotIn(
            "extra-index-url",
            uv,
            "an extra index is searched for every package; declare an explicit index instead",
        )
        cpu_indexes = [index for index in uv["index"] if index["url"] == "https://download.pytorch.org/whl/cpu"]
        self.assertEqual(len(cpu_indexes), 1)
        self.assertTrue(cpu_indexes[0]["explicit"])
        for package in ("torch", "torchaudio"):
            with self.subTest(package=package):
                self.assertEqual(
                    [{"index": cpu_indexes[0]["name"]}],
                    uv["sources"][package],
                )

    def test_torch_packages_are_direct_dependencies(self) -> None:
        # uv applies a source binding only to a dependency the manifest declares
        # itself. torchaudio arrives through beat-this, so without this line it
        # would be resolved from PyPI - against the CUDA torch - while the image
        # installs the +cpu build from the CPU index.
        names = {Requirement(req).name for req in _pyproject()["project"]["dependencies"]}
        self.assertIn("torch", names)
        self.assertIn("torchaudio", names)

    def test_runtime_dependencies_cover_the_web_stack(self) -> None:
        names = {Requirement(req).name for req in _pyproject()["project"]["dependencies"]}
        for required in ("fastapi", "starlette", "uvicorn", "gunicorn", "jinja2"):
            with self.subTest(dependency=required):
                self.assertIn(required, names)


if __name__ == "__main__":
    unittest.main()


class WavesurferVersionTests(unittest.TestCase):
    def setUp(self) -> None:
        version_module.get_wavesurfer_version.cache_clear()
        self.addCleanup(version_module.get_wavesurfer_version.cache_clear)

    def test_environment_wins(self) -> None:
        with mock.patch.dict(os.environ, {"WAVESURFER_VERSION": "9.9.9"}):
            self.assertEqual(version_module.get_wavesurfer_version(), "9.9.9")

    def test_falls_back_to_the_image_file_when_the_entrypoint_was_bypassed(
        self,
    ) -> None:
        env = {k: v for k, v in os.environ.items() if k != "WAVESURFER_VERSION"}
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(version_module, "_read_file", return_value="7.8.9"),
        ):
            self.assertEqual(version_module.get_wavesurfer_version(), "7.8.9")

    def test_garbage_in_the_image_file_is_ignored(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "WAVESURFER_VERSION"}
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(version_module, "_read_file", return_value="<html>nope</html>"),
        ):
            self.assertEqual(version_module.get_wavesurfer_version(), "unavailable")


class LibrespeedVersionTests(unittest.TestCase):
    def setUp(self) -> None:
        version_module.get_librespeed_version.cache_clear()
        self.addCleanup(version_module.get_librespeed_version.cache_clear)

    def test_reads_and_caches_the_installed_cli_version(self) -> None:
        with mock.patch.object(version_module.subprocess, "run") as run:
            run.return_value.stdout = (
                "librespeed-cli v1.0.15 (built on 2026-11-17)\nhttps://github.com/librespeed/speedtest-cli"
            )
            self.assertEqual(version_module.get_librespeed_version(), "1.0.15")
            self.assertEqual(version_module.get_librespeed_version(), "1.0.15")
        run.assert_called_once_with(
            ["librespeed-cli", "--version"], check=True, capture_output=True, text=True, timeout=3
        )

    def test_missing_cli_and_unrecognized_output_are_unavailable(self) -> None:
        with mock.patch.object(version_module.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(version_module.get_librespeed_version(), "unavailable")
        version_module.get_librespeed_version.cache_clear()
        with mock.patch.object(version_module.subprocess, "run") as run:
            run.return_value.stdout = "unrecognized version output"
            self.assertEqual(version_module.get_librespeed_version(), "unavailable")
