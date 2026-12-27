#!/usr/bin/env python3
#
# .github/scripts/prune_replaced.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
#
"""Dispose of attributable superseded same-version objects after successful release.

Modes: preview FILE prints a read-only plan; prune FILE rediscovers before every delete.
The registry has no cross-writer CAS: a writer racing the final check remains a live gap.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import TypedDict

import release_tags
from ci_output import REPO_URL, log, print_header, write_outputs
from release_version import VERSION_RE

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"

DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
ACCEPT = (
    "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
)
HOST = "registry-1.docker.io"
INDEX_TYPES = {"application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json"}
MANIFEST_TYPES = {"application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"}
STATE_PREFIX = "io.fetchly.release."
MAX_OBJECTS = 4096
MAX_PAGES = 100
MAX_BODY = 4 * 1024 * 1024
MAX_REQUESTS = 100000
MAX_SECONDS = 1200
IMAGE_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}/[a-z0-9][a-z0-9_.-]{0,127}")
FALLBACK_RE = re.compile(r"sha256-([0-9a-f]{64})(?:\.[A-Za-z0-9_.-]+)?")


class Intent(TypedDict):
    image: str
    version: str
    candidate: str
    index_digest: str
    replaced_digests: list[str]
    rollback_digest: str


class Plan(TypedDict):
    image: str
    version: str
    candidate: str
    index_digest: str
    rollback_digest: str
    delete_tags: dict[str, str]
    delete_digests: list[str]
    kept_digests: list[str]
    already_gone_digests: list[str]
    retained_tags: dict[str, str]


def validate_intent(value: object, image: str) -> Intent:
    fields = {"image", "version", "candidate", "index_digest", "replaced_digests", "rollback_digest"}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("cleanup requires a typed promotion intent, not a digest list or preview plan")
    if not IMAGE_RE.fullmatch(image) or value["image"] != image:
        raise ValueError("intent image does not match IMAGE_NAME namespace/repository")
    for name in fields - {"replaced_digests"}:
        if not isinstance(value[name], str):
            raise ValueError(f"intent {name} must be a string")
    if not VERSION_RE.fullmatch(value["version"]):
        raise ValueError("invalid release version")
    if not re.fullmatch(rf"candidate-{re.escape(value['version'])}-[0-9]{{1,20}}", value["candidate"]):
        raise ValueError("candidate does not identify the current release run")
    if not release_tags.TAG_RE.fullmatch(value["candidate"]):
        raise ValueError("candidate exceeds the tag limit")
    if not DIGEST_RE.fullmatch(value["index_digest"]) or (
        value["rollback_digest"] and not DIGEST_RE.fullmatch(value["rollback_digest"])
    ):
        raise ValueError("invalid current or rollback digest")
    replaced = value["replaced_digests"]
    if (
        not isinstance(replaced, list)
        or len(replaced) > 512
        or any(not isinstance(item, str) or not DIGEST_RE.fullmatch(item) for item in replaced)
    ):
        raise ValueError("invalid or oversized replacement graph")
    return {**value, "replaced_digests": list(dict.fromkeys(replaced))}


def read_body(response) -> bytes:
    body = response.read(MAX_BODY + 1)
    if len(body) > MAX_BODY:
        raise RuntimeError("HTTP response exceeds the cleanup byte limit")
    return body


def parse_object(body: bytes) -> dict:
    value = json.loads(body)
    if not isinstance(value, dict):
        raise ValueError("registry response must be a JSON object")
    return value


def say(message: str) -> None:
    log("info", message)


class Registry:
    """Bounded registry discovery and separate Docker Hub tag deletion."""

    def __init__(self, image: str, token: str):
        self.image = image
        self.token = token
        self.hub_token = ""
        self.requests = 0
        self.deadline = time.monotonic() + MAX_SECONDS

    def request(self, host: str, method: str, path: str, headers=None, payload=None):
        self.requests += 1
        remaining = self.deadline - time.monotonic()
        if self.requests > MAX_REQUESTS or remaining <= 0:
            raise RuntimeError("cleanup request/time budget exhausted")
        connection = http.client.HTTPSConnection(host, timeout=min(30, remaining))
        try:
            connection.request(method, path, body=payload, headers=headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), read_body(response)
        except (OSError, http.client.HTTPException) as error:
            raise RuntimeError(f"{method} request failed ({type(error).__name__})") from error
        finally:
            connection.close()

    def _request(self, method: str, path: str, headers: dict[str, str] | None = None):
        return self.request(
            HOST,
            method,
            f"/v2/{self.image}/{path}",
            {"Authorization": f"Bearer {self.token}", **(headers or {})},
        )

    def pages(self, endpoint: str):
        path = f"{endpoint}?n=100"
        seen = set()
        for _ in range(MAX_PAGES):
            if path in seen:
                raise RuntimeError("registry pagination loop")
            seen.add(path)
            status, headers, body = self._request("GET", path)
            yield status, parse_object(body) if status == 200 else None
            link = next((value for key, value in headers.items() if key.lower() == "link"), "")
            if not link:
                return
            page = parse_object(body) if status == 200 else {}
            if status == 200 and not page.get("tags", page.get("manifests")):
                raise RuntimeError("empty intermediate registry page")
            match = re.fullmatch(r'<([^<>]+)>;\s*rel="next"', link)
            if match is None or status != 200:
                raise RuntimeError("invalid registry pagination link")
            parts = urllib.parse.urlsplit(match[1])
            if (parts.scheme and parts.scheme != "https") or (parts.netloc and parts.netloc != HOST):
                raise RuntimeError("foreign registry pagination endpoint")
            expected = f"/v2/{self.image}/{endpoint}"
            if parts.path != expected or parts.fragment:
                raise RuntimeError("pagination left the requested repository endpoint")
            path = endpoint + (f"?{parts.query}" if parts.query else "")
        raise RuntimeError("registry pagination limit exceeded")

    def list_tags(self) -> list[str]:
        tags = []
        for status, page in self.pages("tags/list"):
            if status != 200:
                raise RuntimeError(f"listing tags failed: HTTP {status}")
            names = page.get("tags")
            if (
                page.get("name") != self.image
                or not isinstance(names, list)
                or any(not isinstance(name, str) or not release_tags.TAG_RE.fullmatch(name) for name in names)
            ):
                raise RuntimeError("invalid or incomplete tag listing")
            if set(tags).intersection(names) or len(set(names)) != len(names):
                raise RuntimeError("duplicate tags during pagination")
            tags.extend(names)
            if len(tags) > MAX_OBJECTS:
                raise RuntimeError("tag enumeration limit exceeded")
        if not tags:
            raise RuntimeError("empty tag listing cannot authorize deletion")
        return tags

    def manifest(self, reference: str) -> tuple[int, str, dict | None]:
        if not DIGEST_RE.fullmatch(reference) and not release_tags.TAG_RE.fullmatch(reference):
            raise ValueError("invalid manifest reference")
        status, headers, body = self._request("GET", f"manifests/{urllib.parse.quote(reference)}", {"Accept": ACCEPT})
        digest = next((value for key, value in headers.items() if key.lower() == "docker-content-digest"), "")
        if status == 200 and digest != "sha256:" + hashlib.sha256(body).hexdigest():
            raise RuntimeError("manifest content does not match its digest identity")
        return status, digest, parse_object(body) if status == 200 else None

    def referrers(self, digest: str) -> list[dict]:
        if not DIGEST_RE.fullmatch(digest):
            raise ValueError("invalid referrers subject")
        found = []
        for number, (status, page) in enumerate(self.pages(f"referrers/{digest}")):
            if status == 404 and number == 0:
                # Unsupported referrers API is covered by the live fallback-tag graph.
                return []
            if (
                status != 200
                or page.get("schemaVersion") != 2
                or not isinstance(page.get("mediaType"), str)
                or page["mediaType"] not in INDEX_TYPES
            ):
                raise RuntimeError(f"invalid referrers response: HTTP {status}")
            entries = page.get("manifests")
            if not isinstance(entries, list) or len(found) + len(entries) > MAX_OBJECTS:
                raise RuntimeError("invalid or oversized referrers listing")
            for entry in entries:
                descriptor(entry, manifest=True)
            identities = [item["digest"] for item in entries]
            if len(set(identities)) != len(identities) or {item["digest"] for item in found}.intersection(identities):
                raise RuntimeError("duplicate referrers during pagination")
            found.extend(entries)
        return found

    def delete(self, digest: str) -> int:
        if not DIGEST_RE.fullmatch(digest):
            raise ValueError("invalid deletion digest")
        return self._request("DELETE", f"manifests/{digest}")[0]

    def delete_tag(self, tag: str) -> int:
        if not release_tags.TAG_RE.fullmatch(tag):
            raise ValueError("invalid deletion tag")
        return self.request(
            "hub.docker.com",
            "DELETE",
            f"/v2/namespaces/{self.image.split('/')[0]}"
            f"/repositories/{self.image.split('/')[1]}/tags/{urllib.parse.quote(tag)}/",
            {"Authorization": f"Bearer {self.hub_token}"},
        )[0]

    def login_hub(self) -> None:
        status, _, body = self.request(
            "hub.docker.com",
            "POST",
            "/v2/users/login/",
            {"Content-Type": "application/json"},
            json.dumps({"username": os.environ["DOCKERHUB_USERNAME"], "password": os.environ["DOCKERHUB_TOKEN"]}),
        )
        answer = parse_object(body) if status == 200 else {}
        token = answer.get("token") or answer.get("access_token")
        if not isinstance(token, str) or not token or any(char in token for char in "\r\n"):
            raise RuntimeError(f"Docker Hub login failed: HTTP {status}")
        self.hub_token = token


def descriptor(value, *, manifest=False) -> str:
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("digest"), str)
        or not DIGEST_RE.fullmatch(value["digest"])
        or type(value.get("size")) is not int
        or value["size"] <= 0
        or not isinstance(value.get("mediaType"), str)
    ):
        raise ValueError("invalid manifest descriptor")
    if manifest and value["mediaType"] not in INDEX_TYPES | MANIFEST_TYPES:
        raise ValueError("unsupported referenced manifest media type")
    return value["digest"]


def manifest_edges(body) -> tuple[list[str], set[str], str]:
    if not isinstance(body, dict) or body.get("schemaVersion") != 2:
        raise ValueError("invalid manifest schema")
    media = body.get("mediaType")
    if not isinstance(media, str):
        raise ValueError("invalid manifest media type")
    children = []
    associations = set()
    if media in INDEX_TYPES:
        entries = body.get("manifests")
        if not isinstance(entries, list) or not entries or len(entries) > MAX_OBJECTS:
            raise ValueError("invalid index manifest list")
        for entry in entries:
            children.append(descriptor(entry, manifest=True))
            annotations = entry.get("annotations", {})
            if not isinstance(annotations, dict):
                raise ValueError("invalid descriptor annotations")
            subject = annotations.get("vnd.docker.reference.digest")
            if subject is not None:
                if not isinstance(subject, str) or not DIGEST_RE.fullmatch(subject):
                    raise ValueError("invalid Docker attestation subject")
                associations.add(subject)
                children.append(subject)
    elif media in MANIFEST_TYPES:
        descriptor(body.get("config"))
        layers = body.get("layers")
        if not isinstance(layers, list) or len(layers) > MAX_OBJECTS:
            raise ValueError("invalid manifest layers")
        for layer in layers:
            descriptor(layer)
    else:
        raise ValueError("unsupported manifest media type")
    if "subject" in body:
        subject = descriptor(body["subject"], manifest=True)
        children.append(subject)
        associations.add(subject)
    annotations = body.get("annotations", {})
    if not isinstance(annotations, dict) or any(not isinstance(value, str) for value in annotations.values()):
        raise ValueError("invalid manifest annotations")
    previous = annotations.get(f"{STATE_PREFIX}previous-digest", "")
    if previous and not DIGEST_RE.fullmatch(previous):
        raise ValueError("invalid rollback annotation")
    return children, associations, previous


def closure(roots, edges) -> set[str]:
    found = set()
    pending = list(roots)
    while pending:
        digest = pending.pop()
        if digest not in found:
            found.add(digest)
            pending.extend(edges.get(digest, ()))
    return found


def deletion_order(digests, edges, associations) -> list[str]:
    # Parents precede children so a fresh read never needs an already-deleted index child.
    remaining = set(digests)
    ordered = []
    while remaining:
        dependent = {
            child
            for parent in remaining
            for child in edges.get(parent, ())
            if child in remaining and parent not in associations.get(child, ())
        }
        ready = sorted(remaining - dependent)
        if not ready:
            raise RuntimeError("disposal graph has an unsupported reference cycle")
        ordered.extend(ready)
        remaining.difference_update(ready)
    return ordered


def discover(registry, intent: Intent, *, seeds=(), absent=(), protect_tags=False) -> Plan:
    tags = registry.list_tags()
    if (
        not isinstance(tags, list)
        or not tags
        or len(tags) > MAX_OBJECTS
        or any(not isinstance(tag, str) or not release_tags.TAG_RE.fullmatch(tag) for tag in tags)
        or len(set(tags)) != len(tags)
    ):
        raise ValueError("invalid or incomplete tag enumeration")
    bodies, edges, associations, rollbacks, roots = {}, {}, {}, {}, {}
    missing = set()

    def load(reference, *, optional=False):
        if reference in missing and not optional:
            raise RuntimeError(f"required manifest {reference} is missing")
        if reference in bodies or reference in missing:
            return reference
        status, digest, body = registry.manifest(reference)
        if status == 404 and optional:
            missing.add(reference)
            return reference
        if status != 200 or not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
            raise RuntimeError(f"cannot read manifest {reference}: HTTP {status}")
        if DIGEST_RE.fullmatch(reference) and digest != reference:
            raise RuntimeError("manifest digest reference changed identity")
        children, subjects, previous = manifest_edges(body)
        if digest in bodies and body != bodies[digest]:
            raise RuntimeError("manifest changed content during discovery")
        bodies[digest], edges[digest], associations[digest], rollbacks[digest] = body, children, subjects, previous
        if len(bodies) > MAX_OBJECTS:
            raise RuntimeError("manifest graph exceeds cleanup limit")
        return digest

    for tag in sorted(tags):
        roots[tag] = load(tag)
    for tag in (intent["version"], intent["candidate"]):
        if roots.get(tag) != intent["index_digest"]:
            raise RuntimeError("current version/candidate no longer match promotion intent")
    if "latest" not in roots:
        raise RuntimeError("latest graph is missing; cleanup cannot proceed")
    state = bodies[intent["index_digest"]].get("annotations", {})
    if (
        state.get(f"{STATE_PREFIX}version") != intent["version"]
        or state.get(f"{STATE_PREFIX}previous-digest") != intent["rollback_digest"]
        or state.get(f"{STATE_PREFIX}replaced-digests") != ",".join(intent["replaced_digests"])
    ):
        raise RuntimeError("promotion intent does not match captured candidate annotations")
    old_pattern = re.compile(rf"candidate-{re.escape(intent['version'])}-([0-9]{{1,20}})")
    current_run = int(intent["candidate"].rsplit("-", 1)[1])
    obsolete = {
        tag: digest
        for tag, digest in roots.items()
        if (match := old_pattern.fullmatch(tag)) and int(match[1]) < current_run
    }
    disposal_roots = set(intent["replaced_digests"]) | set(obsolete.values()) | set(seeds)
    for digest in sorted(disposal_roots):
        load(digest, optional=digest in absent)
    if intent["rollback_digest"]:
        load(intent["rollback_digest"])
    scanned = set()
    while pending := set(bodies) - scanned:
        for digest in sorted(pending):
            scanned.add(digest)
            for child in edges[digest]:
                load(child, optional=child in associations[digest] and child in absent)
            for entry in registry.referrers(digest):
                attached = load(descriptor(entry, manifest=True))
                if digest not in associations[attached]:
                    raise RuntimeError("referrer does not identify its requested subject")
                edges[digest].append(attached)
    disposal = closure(disposal_roots, edges)
    fallback = {}
    for tag, digest in roots.items():
        if match := FALLBACK_RE.fullmatch(tag):
            subject = f"sha256:{match[1]}"
            subjects = set().union(*(associations.get(item, set()) for item in closure([digest], edges)))
            associations[digest].update(subjects)
            if subjects == {subject} and subject in disposal:
                fallback[tag] = digest
    disposal = closure(disposal_roots | set(fallback.values()), edges)
    retained = {
        tag: digest for tag, digest in roots.items() if protect_tags or (tag not in obsolete and tag not in fallback)
    }
    protected_roots = set(retained.values())
    for tag, digest in retained.items():
        if match := FALLBACK_RE.fullmatch(tag):
            subject = f"sha256:{match[1]}"
            if subject in bodies or subject in disposal:
                load(subject)
                protected_roots.add(subject)
            associations[digest].add(subject)
    if intent["rollback_digest"]:
        protected_roots.add(intent["rollback_digest"])
    protected = set()
    while protected != (following := closure(protected_roots, edges)):
        protected = following
        for item in protected:
            if previous := rollbacks.get(item):
                load(previous)
                protected_roots.add(previous)
        # Newly found rollback roots need the same recursive reference discovery.
        while pending := set(bodies) - scanned:
            for digest in sorted(pending):
                scanned.add(digest)
                for child in edges[digest]:
                    load(child)
                for entry in registry.referrers(digest):
                    attached = load(descriptor(entry, manifest=True))
                    if digest not in associations[attached]:
                        raise RuntimeError("referrer does not identify its requested subject")
                    edges[digest].append(attached)
        protected_roots.update(item for item, subjects in associations.items() if subjects & protected)
    if protected & missing:
        raise RuntimeError("protected reference graph contains a missing manifest")
    deletable = disposal - protected - missing
    delete_tags = {
        tag: digest for tag, digest in {**obsolete, **fallback}.items() if tag in obsolete or digest in deletable
    }
    return {
        **{key: intent[key] for key in ("image", "version", "candidate", "index_digest", "rollback_digest")},
        "delete_tags": dict(sorted(delete_tags.items())),
        "delete_digests": deletion_order(deletable, edges, associations),
        "kept_digests": sorted(disposal & protected),
        "already_gone_digests": sorted(disposal & missing),
        "retained_tags": dict(
            sorted({**retained, **{tag: roots[tag] for tag in fallback if tag not in delete_tags}}.items())
        ),
    }


def recovery_targets(recovery: object, intent: Intent) -> list[str]:
    if recovery is None:
        return []
    if not isinstance(recovery, dict) or any(
        recovery.get(key) != intent[key] for key in ("image", "version", "candidate", "index_digest", "rollback_digest")
    ):
        raise ValueError("recovery checkpoint does not belong to this promotion intent")
    targets = []
    for key in ("delete_digests", "kept_digests", "already_gone_digests"):
        values = recovery.get(key)
        if not isinstance(values, list) or any(
            not isinstance(value, str) or not DIGEST_RE.fullmatch(value) for value in values
        ):
            raise ValueError("invalid recovery checkpoint manifest identities")
        targets.extend(values)
    if len(targets) > MAX_OBJECTS:
        raise ValueError("recovery checkpoint exceeds the manifest limit")
    tags = recovery.get("delete_tags")
    if not isinstance(tags, dict) or any(
        not isinstance(tag, str)
        or not release_tags.TAG_RE.fullmatch(tag)
        or not isinstance(digest, str)
        or not DIGEST_RE.fullmatch(digest)
        for tag, digest in tags.items()
    ):
        raise ValueError("invalid recovery checkpoint tag identities")
    return list(dict.fromkeys(targets))


def preview(registry, intent: object, recovery=None) -> Plan:
    validated = validate_intent(intent, registry.image)
    targets = recovery_targets(recovery, validated)
    return discover(registry, validated, seeds=targets, absent=[*validated["replaced_digests"], *targets])


def prune(registry, intent: object, recovery=None) -> dict:
    validated = validate_intent(intent, registry.image)
    captured = validated["replaced_digests"]
    recovered = recovery_targets(recovery, validated)
    plan = discover(registry, validated, seeds=recovered, absent=[*captured, *recovered])
    if recovery is not None:
        plan["delete_digests"] = [digest for digest in plan["delete_digests"] if digest in recovered]
        plan["delete_tags"] = {
            tag: digest for tag, digest in plan["delete_tags"].items() if recovery["delete_tags"].get(tag) == digest
        }
    targets = set(plan["delete_digests"]) | set(plan["kept_digests"]) | set(captured)
    result = {
        "plan": plan,
        "deleted_tags": [],
        "deleted_digests": [],
        "kept_digests": list(plan["kept_digests"]),
        "error": None,
    }
    try:
        if plan["delete_tags"]:
            registry.login_hub()
        for tag, expected in plan["delete_tags"].items():
            fresh = discover(registry, validated, seeds=targets, absent=targets)
            status, digest, _ = registry.manifest(tag)
            if status == 404:
                result["deleted_tags"].append(tag)
                continue
            if status != 200 or digest != expected:
                raise RuntimeError(f"obsolete tag {tag} changed before deletion")
            if fresh["delete_tags"].get(tag) != expected:
                continue
            status = registry.delete_tag(tag)
            if status not in (202, 204, 404):
                raise RuntimeError(f"tag deletion failed: HTTP {status}")
            result["deleted_tags"].append(tag)
        for digest in plan["delete_digests"]:
            fresh = discover(registry, validated, seeds=targets, absent=targets, protect_tags=True)
            if digest not in fresh["delete_digests"]:
                result["kept_digests"].append(digest)
                continue
            status = registry.delete(digest)
            if status not in (202, 204, 404):
                raise RuntimeError(f"manifest deletion failed: HTTP {status}")
            result["deleted_digests"].append(digest)
    except (RuntimeError, ValueError, OSError) as error:
        result["error"] = str(error)
    return result


def login(image: str) -> Registry:
    if not IMAGE_RE.fullmatch(image):
        raise ValueError("invalid IMAGE_NAME namespace/repository")
    basic = base64.b64encode(f"{os.environ['DOCKERHUB_USERNAME']}:{os.environ['DOCKERHUB_TOKEN']}".encode()).decode()
    scope = urllib.parse.quote(f"repository:{image}:pull,delete")
    connection = http.client.HTTPSConnection("auth.docker.io", timeout=30)
    try:
        connection.request(
            "GET", f"/token?service=registry.docker.io&scope={scope}", headers={"Authorization": f"Basic {basic}"}
        )
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"registry token request failed: HTTP {response.status}")
        answer = parse_object(read_body(response))
    except (OSError, http.client.HTTPException) as error:
        raise RuntimeError(f"registry token request failed ({type(error).__name__})") from error
    finally:
        connection.close()
    token = answer.get("token") if isinstance(answer, dict) else None
    if not isinstance(token, str) or not token or any(char in token for char in "\r\n"):
        raise RuntimeError("registry token response holds no token")
    return Registry(image, token)


def main(argv: list[str]) -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    if len(argv) == 2 and argv[1] == "checkpoint-id":
        try:
            checkpoint_id()
        except (RuntimeError, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
            log("error", str(error))
            return 1
        return 0
    if len(argv) not in {3, 5} or argv[1] not in {"preview", "prune"} or (len(argv) == 5 and argv[3] != "--recovery"):
        say("usage: prune_replaced.py preview|prune FILE [--recovery CHECKPOINT] | checkpoint-id")
        return 2
    try:
        image = os.environ["IMAGE_NAME"]
        with Path(argv[2]).open("rb") as handle:
            data = handle.read(MAX_BODY + 1)
        if len(data) > MAX_BODY:
            raise ValueError("cleanup intent exceeds the byte limit")
        intent = validate_intent(parse_object(data), image)
        recovery = None
        if len(argv) == 5:
            with Path(argv[4]).open("rb") as handle:
                checkpoint = handle.read(MAX_BODY + 1)
            if len(checkpoint) > MAX_BODY:
                raise ValueError("recovery checkpoint exceeds the byte limit")
            recovery = parse_object(checkpoint)
            recovery_targets(recovery, intent)
        registry = login(image)
        result = preview(registry, intent, recovery) if argv[1] == "preview" else prune(registry, intent, recovery)
        sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")
        if result.get("error"):
            log("error", result["error"])
            return 1
    except (RuntimeError, ValueError, OSError, KeyError) as error:
        log("error", str(error))
        return 1
    return 0


def checkpoint_id() -> None:
    repository, run_id = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_RUN_ID"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository) or not re.fullmatch(r"[0-9]+", run_id):
        raise ValueError("invalid current-run artifact identity")
    result = subprocess.run(
        ["gh", "api", f"repos/{repository}/actions/runs/{run_id}/artifacts", "--paginate", "--slurp"],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    pages = json.loads(result.stdout)
    if not isinstance(pages, list) or not pages or len(pages) > MAX_PAGES:
        raise ValueError("incomplete current-run artifact listing")
    matches = []
    for page in pages:
        if not isinstance(page, dict) or not isinstance(page.get("artifacts"), list):
            raise ValueError("invalid current-run artifact listing")
        for artifact in page["artifacts"]:
            if not isinstance(artifact, dict):
                raise ValueError("invalid current-run artifact record")
            if artifact.get("name") == "registry-cleanup-checkpoint":
                if artifact.get("expired") is not False or type(artifact.get("id")) is not int or artifact["id"] <= 0:
                    raise ValueError("unavailable registry cleanup checkpoint")
                matches.append(str(artifact["id"]))
    if len(matches) > 1:
        raise ValueError("ambiguous registry cleanup checkpoints")
    write_outputs({"checkpoint_id": matches[0] if matches else ""})


if __name__ == "__main__":
    sys.exit(main(sys.argv))
