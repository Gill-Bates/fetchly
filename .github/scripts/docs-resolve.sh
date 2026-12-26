#!/usr/bin/env bash
# Description: Resolve the docs-only environment once and retain its complete frozen scan input.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/docs-resolve.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(python3 mkdir)

main() {
    require_tools "$@"
    mkdir -p "${RUNNER_TEMP:?}/docs-scan" || exit "$?"
    python3 tools/pyproject-deps.py docs > "$RUNNER_TEMP/requirements-docs.txt" || exit "$?"
    python3 -m venv "$RUNNER_TEMP/docs-env" || exit "$?"
    "$RUNNER_TEMP/docs-env/bin/python" -m pip install --quiet --upgrade pip 2>&1 | filter_output || exit "$?"
    "$RUNNER_TEMP/docs-env/bin/python" -m pip install --quiet -r "$RUNNER_TEMP/requirements-docs.txt" \
        2>&1 | filter_output || exit "$?"
    "$RUNNER_TEMP/docs-env/bin/python" -m pip freeze --all > "$RUNNER_TEMP/docs-scan/requirements.txt" || exit "$?"
    filter_output < "$RUNNER_TEMP/docs-scan/requirements.txt" || exit "$?"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
