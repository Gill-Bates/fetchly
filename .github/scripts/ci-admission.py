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
SHA_RE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], capture_output=True, timeout=30, check=True).stdout


def selection(event: str, sha: str, payload: dict, *, ref: str = "") -> tuple[str, str]:
    if SHA_RE.fullmatch(sha) is None or git("rev-parse", "HEAD").decode().strip() != sha:
        raise ValueError("Source checkout does not match the event commit")
    base, head = "", sha
    paths = None
    if event in ("push", "pull_request") and not (event == "push" and ref and not ref.startswith("refs/heads/")):
        if event == "push":
            base, head = payload["before"], payload["after"]
            if head != sha:
                raise ValueError("Push comparison does not match the event commit")
        else:
            base, head = payload["pull_request"]["base"]["sha"], payload["pull_request"]["head"]["sha"]
        if not all(isinstance(value, str) and SHA_RE.fullmatch(value) for value in (base, head)):
            raise ValueError("Invalid source comparison commit")
        if set(head) == {"0"}:
            raise ValueError("Source comparison has no head commit")
        if set(base) != {"0"}:
            if git("rev-parse", "--is-shallow-repository").strip() != b"false":
                raise ValueError("Source comparison requires complete Git history")
            for commit in (base, head):
                git("cat-file", "-e", f"{commit}^{{commit}}")
            if event == "pull_request":
                base = git("merge-base", "--all", base, head).decode().strip()
                if SHA_RE.fullmatch(base) is None:
                    raise ValueError("Pull request comparison has no unique merge base")
            # Disabling rename detection retains both deleted and added paths, without API file-list limits.
            changed = git("diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", base, head, "--")
            if changed and not changed.endswith(b"\0"):
                raise ValueError("Source comparison returned incomplete paths")
            paths = changed[:-1].decode("utf-8").split("\0") if changed else []
            if any(not path for path in paths):
                raise ValueError("Source comparison returned malformed paths")
    scope = "trivy-only" if paths == [".trivyignore"] else "full"
    evidence = {"version": 1, "event": event, "sha": sha, "base": base, "head": head, "paths": paths}
    # Only the one-path waiver needs a path list; full coverage never depends on enumerating unaffected areas.
    if scope == "full":
        evidence["paths"] = None
    return scope, json.dumps(evidence, separators=(",", ":"))


def validate_selection(outputs: dict, event: str, sha: str, *, ref: str = "") -> str:
    scope = outputs.get("scope")
    evidence = json.loads(outputs.get("evidence", ""))
    if (
        scope not in ("full", "trivy-only")
        or not isinstance(evidence, dict)
        or set(evidence) != {"version", "event", "sha", "base", "head", "paths"}
        or type(evidence["version"]) is not int
        or evidence["version"] != 1
        or evidence["event"] != event
        or evidence["sha"] != sha
        or not isinstance(sha, str)
        or SHA_RE.fullmatch(sha) is None
        or any(not isinstance(evidence[key], str) for key in ("base", "head"))
        or SHA_RE.fullmatch(evidence["head"]) is None
        or set(evidence["head"]) == {"0"}
        or (evidence["base"] != "" and SHA_RE.fullmatch(evidence["base"]) is None)
    ):
        raise ValueError("CI selection evidence is missing or malformed")
    if scope == "trivy-only" and (
        event not in ("push", "pull_request")
        or evidence["paths"] != [".trivyignore"]
        or not evidence["base"]
        or set(evidence["base"]) == {"0"}
        or evidence["base"] == evidence["head"]
        or (event == "push" and evidence["head"] != sha)
        or (event == "push" and ref and not ref.startswith("refs/heads/"))
    ):
        raise ValueError("CI selection evidence does not prove a .trivyignore-only change")
    if scope == "full" and evidence["paths"] is not None:
        raise ValueError("Full CI selection evidence is malformed")
    return scope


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


def required(raw: str, event: str, ref: str, sha: str) -> None:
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
    scope = validate_selection(outputs, event, sha, ref=ref)
    failed = aggregate(json.dumps(results), scope=scope)
    if failed:
        raise ValueError(f"Required CI coverage failed or did not run: {', '.join(failed)}")
    log("info", f"Required CI succeeded with validated {scope} coverage")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(f"### Required CI\nPassed with validated `{scope}` coverage.\n")


def main(argv: list[str] | None = None) -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("admit", "aggregate"))
    args = parser.parse_args(argv)
    try:
        event, ref = os.environ["GITHUB_EVENT_NAME"], os.environ["GITHUB_REF"]
        if args.command == "admit":
            state = admit(event, ref, os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"])
            outputs = {"state": state}
            if state == "run":
                payload = {}
                if event in ("push", "pull_request"):
                    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
                    if not isinstance(payload, dict):
                        raise ValueError("Source event payload is malformed")
                scope, evidence = selection(event, os.environ["GITHUB_SHA"], payload, ref=ref)
                outputs.update(scope=scope, evidence=evidence)
            write_outputs(outputs)
        else:
            required(os.environ.get("CI_RESULTS", ""), event, ref, os.environ["GITHUB_SHA"])
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        log("error", str(exc))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if args.command == "aggregate" and summary:
            with Path(summary).open("a", encoding="utf-8") as handle:
                handle.write("### Required CI\nCoverage failed or did not run; see the gate diagnostics.\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
