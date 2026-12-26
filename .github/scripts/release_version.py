"""The common release admission version rule (three components, optional prerelease)."""

import re

VERSION_PATTERN = r"^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$"
VERSION_RE = re.compile(VERSION_PATTERN)
