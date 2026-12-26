#!/usr/bin/env bash
# Description: Install the selected Playwright engines and their required system libraries.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/ui-install-browsers.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(npm)

main() {
    require_tools "$@"
    local -a engines
    case "${UI_LINT_BROWSERS:?}" in
        chromium|chromium,webkit|chromium,webkit,firefox) ;;
        *) log error 'Unsupported Playwright engine selection'; exit 1 ;;
    esac
    IFS=, read -r -a engines <<< "$UI_LINT_BROWSERS"
    log info "installing engines: ${engines[*]}"
    npm --prefix tools/ui-lint exec -- playwright install --with-deps "${engines[@]}" \
        2>&1 | filter_output || exit "$?"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
