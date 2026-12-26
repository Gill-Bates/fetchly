#!/usr/bin/env python3
"""Validate release admission and reuse the exact SHA's latest main push CI result."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from ci_output import REPO_URL, log, print_header, write_outputs
from release_publish import REPO_RE, VERSION_RE

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def successful_gate(pages: list[dict], sha: str) -> dict:
    runs = [
        run
        for page in pages
        for run in page["workflow_runs"]
        if run.get("event") == "push" and run.get("head_branch") == "main" and run.get("head_sha") == sha
    ]
    if not runs:
        raise ValueError("CI never ran on this exact main push SHA; tag a commit CI tested, waiting will not help")
    latest = max(runs, key=lambda run: run["run_number"])
    if latest.get("status") != "completed":
        raise ValueError("The latest exact-SHA main push CI run is still running; rerun this release after it finishes")
    if latest.get("conclusion") != "success":
        raise ValueError("The latest exact-SHA main push CI run did not succeed")
    return latest


def gate_pages(repository: str, sha: str) -> list[dict]:
    pages = []
    for page in range(1, 10001):
        endpoint = (
            f"repos/{repository}/actions/workflows/ci.yml/runs?head_sha={sha}"
            f"&event=push&branch=main&per_page=100&page={page}"
        )
        result = subprocess.run(["gh", "api", endpoint], capture_output=True, text=True, timeout=30, check=True)
        payload = json.loads(result.stdout)
        if not isinstance(payload, dict) or not isinstance(payload.get("workflow_runs"), list):
            raise ValueError("CI API returned an incomplete run listing")
        pages.append(payload)
        if len(payload["workflow_runs"]) < 100:
            return pages
    raise ValueError("CI run listing exceeded the pagination bound")


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    try:
        if os.environ["GITHUB_REF_TYPE"] != "tag":
            raise ValueError("Release must run from a tag, not a branch")
        version = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        if not VERSION_RE.fullmatch(version) or os.environ["GITHUB_REF_NAME"] != f"v{version}":
            raise ValueError("Release tag must match the manifest's X.Y.Z version (optional prerelease suffix)")
        sha = os.environ["GITHUB_SHA"]
        repository = os.environ["GITHUB_REPOSITORY"]
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
            raise ValueError("Invalid release commit SHA")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError("Invalid repository identifier")
        image_name = f"{os.environ.get('DOCKERHUB_NAMESPACE', '')}/fetchly"
        if not REPO_RE.fullmatch(image_name):
            raise ValueError("Set repository variable DOCKERHUB_USERNAME to a valid lowercase Docker Hub namespace")
        subprocess.run(
            ["git", "fetch", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main"],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        subprocess.run(
            ["git", "merge-base", "--is-ancestor", sha, "origin/main"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        gate = successful_gate(gate_pages(repository, sha), sha)
        date = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        write_outputs(
            {
                "version": version,
                "tag": f"v{version}",
                "build_date": date,
                "apt_cache_date": date.split("T")[0],
                "ci_run_id": str(gate["id"]),
                "image_name": image_name,
            }
        )
        log("info", f"Reused successful main push CI run {gate['id']} for the exact release SHA")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        log("error", str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
