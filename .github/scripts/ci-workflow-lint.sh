#!/usr/bin/env bash
# Description: Install the vetted actionlint and lint workflows with exact approved compatibility exceptions.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/ci-workflow-lint.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(python pip shellcheck)

main() {
    require_tools "$@"
    python -m pip install --upgrade pip 2>&1 | filter_output || exit "$?"
    pip install actionlint-py==1.7.12.25 2>&1 | filter_output || exit "$?"
    # Maintainer-approved same-commit exceptions include $/ actions and queue (2026-12-26).
    # actionlint 1.7.12 rejects these supported constructs; remove each exact exception once supported.
    actionlint -ignore '^reusable workflow call "\$/\.github/workflows/(ci|wheels)\.yml" at "uses" is not following the format "owner/repo/path/to/workflow\.yml@ref" nor "\./path/to/workflow\.yml"\. see https://docs\.github\.com/en/actions/learn-github-actions/reusing-workflows for more details$' \
        -ignore '^specifying action "\$/\.github" in invalid format because ref is missing\. available formats are "\{owner\}/\{repo\}@\{ref\}" or "\{owner\}/\{repo\}/\{path\}@\{ref\}"$' \
        -ignore '^unexpected key "queue" for "concurrency" section\. expected one of "cancel-in-progress", "group"$' \
        2>&1 | filter_output || exit "$?"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
