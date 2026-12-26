#!/usr/bin/env python3
#
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

# Fetchly native-package import verification.
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Check Fetchly's installed native modules without unused auth extras.

File: docker/check_private_imports.py
"""

import argparse
import importlib
import sys
from pathlib import Path

from tools.private_wheels import native_modules

# Auth toolkit documents these modules as requiring extras Fetchly does not use.
UNUSED_OPTIONAL_MODULES = frozenset({"gillbates_auth_toolkit.login_code_mail", "gillbates_auth_toolkit.passkeys"})


def check_imports(site_packages: Path) -> list[str]:
    modules = [name for name in native_modules(site_packages, "gillbates-") if name not in UNUSED_OPTIONAL_MODULES]
    if not modules:
        raise ValueError(f"no compiled gillbates-* module to check in {site_packages}")
    for module in modules:
        importlib.import_module(module)
    return modules


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site_packages", type=Path)
    args = parser.parse_args(argv)
    try:
        modules = check_imports(args.site_packages)
    except (ImportError, OSError, ValueError) as error:
        sys.stderr.write(f"ERROR: {type(error).__name__}: {error}\n")
        return 1
    sys.stdout.write("\n".join(modules) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
