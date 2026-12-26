#!/usr/bin/env python3
"""Bridge release shell headers and log lines to the shared CI output helper."""

import argparse
import sys
from pathlib import Path

from ci_output import log, print_header


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("header", "info", "warning", "error", "filter"))
    parser.add_argument("value", nargs="?", default="")
    args = parser.parse_args()
    if args.mode == "header":
        script = Path(args.value)
        fields = dict(
            line[2:].split(": ", 1)
            for line in script.read_text(encoding="utf-8").splitlines()
            if line.startswith(("# Description: ", "# Author: ", "# Help: "))
        )
        print_header(script, fields["Description"], fields["Author"], fields["Help"])
    elif args.mode == "filter":
        for line in sys.stdin:
            log("info", line.rstrip("\n"))
    else:
        log(args.mode, args.value)
    return 0


if __name__ == "__main__":
    sys.exit(main())
