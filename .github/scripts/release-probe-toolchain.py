#!/usr/bin/env python3
"""Verify release toolchain probes and expected build identities."""

import os
from pathlib import Path

from ci_output import REPO_URL, log, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    from app.utils.version import (
        get_build_info,
        get_ffmpeg_version,
        get_js_runtime_version,
        get_version,
        get_wavesurfer_version,
        get_ytdlp_ejs_version,
        get_ytdlp_version,
    )

    failures = []
    probes = {
        "ffmpeg": get_ffmpeg_version(),
        "yt-dlp": get_ytdlp_version(),
        "yt-dlp-ejs": get_ytdlp_ejs_version(),
        "deno": get_js_runtime_version(),
        "wavesurfer": get_wavesurfer_version(),
    }
    for name, value in probes.items():
        log("info", f"{name}: {value}")
        if value == "unavailable":
            failures.append(f"{name} does not resolve inside the running image")
    version = get_version()
    build_info = get_build_info()
    log("info", f"VERSION (from pyproject.toml): {version}")
    log("info", f"BUILD_INFO: {build_info}")
    expected_version = os.environ["EXPECTED_VERSION"]
    expected_build_info = os.environ["EXPECTED_BUILD_INFO"]
    if version != expected_version:
        failures.append(f"VERSION is {version!r}, expected {expected_version!r}")
    if build_info != expected_build_info:
        failures.append(f"BUILD_INFO is {build_info!r}, expected {expected_build_info!r}")
    for failure in failures:
        log("error", failure)
    if failures:
        return 1
    log("info", "Toolchain and build metadata OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
