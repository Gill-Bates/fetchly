#!/usr/bin/env python3
#
# tests/test_pyproject_deps.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""tools/pyproject-deps.py: the ci profile is what the pipeline installs for the test job."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_TOOL = Path(__file__).resolve().parent.parent / "tools" / "pyproject-deps.py"
_spec = importlib.util.spec_from_file_location("pyproject_deps", _TOOL)
pyproject_deps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pyproject_deps)


def _run(*args: str) -> list[str]:
    out = io.StringIO()
    with patch.object(sys, "argv", ["pyproject-deps.py", *args]), contextlib.redirect_stdout(out):
        pyproject_deps.main()
    return out.getvalue().splitlines()


def _names(requirements: list[str]) -> set[str]:
    return {pyproject_deps.requirement_name(r) for r in requirements}


def test_export_header_keeps_stdout_a_requirements_only_channel(capsys):
    requirements = _run("docs")
    assert requirements and all("==" in line for line in requirements)
    header = capsys.readouterr().err
    assert header.startswith("Script: pyproject-deps.py\n")
    assert "Source: tools/pyproject-deps.py\n" in header


class ProfileTests(unittest.TestCase):
    def test_ci_profile_keeps_tooling_and_web_stack_but_drops_the_audio_toolchain(self) -> None:
        names = _names(_run("--profile", "ci"))
        self.assertTrue({"pytest", "ruff", "fastapi"} <= names)
        self.assertFalse(names & {"torch", "torchaudio", "beat-this", "essentia"})

    def test_web_profile_is_the_ci_profile_without_the_dev_tooling(self) -> None:
        web = _names(_run("--profile", "web"))
        self.assertIn("fastapi", web)
        self.assertFalse(web & {"pytest", "ruff", "torch", "torchaudio", "beat-this", "essentia"})
        self.assertEqual(_names(_run("--profile", "ci")) - web, _names(_run("dev")))

    def test_without_private_drops_only_the_gillbates_packages(self) -> None:
        for profile in ("web", "ci"):
            with self.subTest(profile=profile):
                full = _names(_run("--profile", profile))
                public = _names(_run("--profile", profile, "--without-private"))
                self.assertTrue(any(n.startswith("gillbates-") for n in full))
                self.assertEqual(full - public, {n for n in full if n.startswith("gillbates-")})

    def test_profile_rejects_a_group_or_manual_excludes(self) -> None:
        for profile in ("web", "ci"):
            for extra in (["dev"], ["--exclude", "torch"]):
                with (
                    self.subTest(profile=profile, extra=extra),
                    contextlib.redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit),
                ):
                    _run("--profile", profile, *extra)

    def test_a_removed_audio_dependency_fails_instead_of_silently_passing(self) -> None:
        manifest = (
            '[project]\nname = "x"\nversion = "0"\ndependencies = ["fastapi"]\n'
            '[project.optional-dependencies]\ndev = ["pytest"]\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pyproject.toml"
            path.write_text(manifest, encoding="utf-8")
            with self.assertRaises(SystemExit) as ctx:
                _run("--profile", "ci", "--pyproject", str(path))
        self.assertIn("beat-this", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
