#!/usr/bin/env bash
# Description: Verify compiled private-package content and required native imports.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-verify-private.sh

DEPENDENCIES=(docker python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    python3 .github/scripts/private_wheel_consumer.py --lock uv.lock expected > "$RUNNER_TEMP/expected-private.txt"
    docker run --rm --network none --entrypoint python \
      -v "$RUNNER_TEMP/wheel-artifact/checker:/check:ro" -v "$RUNNER_TEMP/expected-private.txt:/expected.txt:ro" \
      "$IMAGE_ID" /check/check_private_packages.py tree /venv/lib/python3.14/site-packages \
      --expected /expected.txt --local-wheel-prefix file:///tmp/libs-wheels/
    # Consumer imports exclude only the two unused auth extras; the shared allowlist stays exhaustive.
    docker run --rm --network none --entrypoint python \
      -v "$PWD/docker/check_private_imports.py:/check/check_private_imports.py:ro" \
      -v "$PWD/tools/private_wheels.py:/check/tools/private_wheels.py:ro" \
      "$IMAGE_ID" /check/check_private_imports.py /venv/lib/python3.14/site-packages >/dev/null
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
