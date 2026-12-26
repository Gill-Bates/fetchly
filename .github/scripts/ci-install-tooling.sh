#!/usr/bin/env bash
# Description: Install the manifest's development tooling for the lint job.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/ci-install-tooling.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(python pip)

main() {
    require_tools "$@"
    python -m pip install --upgrade pip 2>&1 | filter_output || exit "$?"
    python tools/pyproject-deps.py dev > "${RUNNER_TEMP:?}/requirements-ci.txt" || exit "$?"
    pip install --only-binary=:all: -r "$RUNNER_TEMP/requirements-ci.txt" 2>&1 | filter_output || exit "$?"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
