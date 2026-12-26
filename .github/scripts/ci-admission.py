#!/usr/bin/env python3
"""Admit distinct source runs and fail closed on incomplete required CI coverage."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode

from ci_gate import REQUIRED_JOBS, aggregate
from ci_output import REPO_URL, log, print_header, write_outputs

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def duplicate_allowed(event: str, ref: str) -> bool:
    return event == "push" and ref.startswith("refs/heads/") and ref != "refs/heads/main"


def admit(event: str, ref: str, repository: str, sha: str) -> str:
    if not duplicate_allowed(event, ref):
        return "run"
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) is None:
        raise ValueError("Invalid source repository identity")
    if re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", sha) is None:
        raise ValueError("Invalid source commit identity")
    owner = repository.split("/", 1)[0]
    branch = ref.removeprefix("refs/heads/")
    query = urlencode({"state": "open", "head": f"{owner}:{branch}", "base": "main", "per_page": "100"})
    response = subprocess.run(
        ["gh", "api", "--method", "GET", f"repos/{repository}/pulls?{query}"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if response.returncode:
        raise ValueError("Pull request admission lookup failed; source checks were not waived")
    rows = json.loads(response.stdout)
    if not isinstance(rows, list) or len(rows) >= 100:
        raise ValueError("Pull request admission lookup is malformed or incomplete")
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("head"), dict) or not isinstance(row.get("base"), dict):
            raise ValueError("Malformed pull request admission record")
        head, base = row["head"], row["base"]
        if (
            row.get("state") == "open"
            and head.get("ref") == branch
            and head.get("sha") == sha
            and isinstance(head.get("repo"), dict)
            and head["repo"].get("full_name") == repository
            and base.get("ref") == "main"
            and isinstance(base.get("repo"), dict)
            and base["repo"].get("full_name") == repository
        ):
            return "duplicate"
    return "run"


def required(raw: str, event: str, ref: str) -> None:
    results = json.loads(raw)
    if not isinstance(results, dict) or set(results) != {*REQUIRED_JOBS, "admission"}:
        raise ValueError("CI results do not contain the complete required job set and admission")
    admission = results.pop("admission")
    if not isinstance(admission, dict) or admission.get("result") != "success":
        raise ValueError("CI admission failed or did not run")
    outputs = admission.get("outputs")
    if not isinstance(outputs, dict) or outputs.get("state") not in ("run", "duplicate"):
        raise ValueError("CI admission state is missing or malformed")
    if outputs["state"] == "duplicate":
        if not duplicate_allowed(event, ref) or any(
            not isinstance(value, dict) or value.get("result") != "skipped" for value in results.values()
        ):
            raise ValueError("Duplicate source run has unexpected event or job results")
        log("info", "Duplicate non-main push: exact head is covered by an open main-target pull request")
        return
    failed = aggregate(json.dumps(results))
    if failed:
        raise ValueError(f"Required CI coverage failed or did not run: {', '.join(failed)}")


def main(argv: list[str] | None = None) -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("admit", "aggregate"))
    args = parser.parse_args(argv)
    try:
        event, ref = os.environ["GITHUB_EVENT_NAME"], os.environ["GITHUB_REF"]
        if args.command == "admit":
            state = admit(event, ref, os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"])
            write_outputs({"state": state})
        else:
            required(os.environ.get("CI_RESULTS", ""), event, ref)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        log("error", str(exc))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if args.command == "aggregate" and summary:
            with Path(summary).open("a", encoding="utf-8") as handle:
                handle.write("### Required CI\nCoverage failed or did not run; see the gate diagnostics.\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
