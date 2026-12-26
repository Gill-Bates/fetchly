#!/usr/bin/env bash
# Description: Build the isolated documentation with the unchanged strict production command.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/docs-build.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(zensical)

main() {
    require_tools "$@"
    OUTPUT="$PWD/$OUTPUT"
    cd "${RUNNER_TEMP:?}/docs-build" || exit "$?"
    zensical build --config-file zensical.toml --strict --clean 2>&1 | filter_output || exit "$?"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
