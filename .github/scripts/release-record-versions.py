#!/usr/bin/env python3
"""Record runtime and distribution versions without architecture-specific identities."""

import platform
import sys
from importlib import metadata
from pathlib import Path

from ci_output import REPO_URL, print_header

__author__ = "Gill-Bates"
SCRIPT = Path(__file__).resolve()
HELP_URL = f"{REPO_URL}/blob/main/.github/scripts/{SCRIPT.name}"


def main() -> int:
    print_header(SCRIPT, __doc__.splitlines()[0], __author__, HELP_URL)
    from app.utils.version import (
        get_ffmpeg_version,
        get_js_runtime_version,
        get_version,
        get_wavesurfer_version,
        get_ytdlp_ejs_version,
        get_ytdlp_version,
    )

    # All distributions belong here; a transitive dependency can drift between architectures too.
    versions = {
        "python": platform.python_version(),
        "fetchly": get_version(),
        "ffmpeg": get_ffmpeg_version(),
        "yt-dlp": get_ytdlp_version(),
        "yt-dlp-ejs": get_ytdlp_ejs_version(),
        "deno": get_js_runtime_version(),
        "wavesurfer": get_wavesurfer_version(),
        "essentia-commit": (Path(sys.prefix) / ".essentia-commit").read_text().strip(),
    }
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if name:
            versions[f"pypi:{name.lower().replace('_', '-')}"] = dist.version
    for name, value in sorted(versions.items()):
        sys.stdout.write(f"{name}={value}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
