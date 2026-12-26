#!/usr/bin/env bash
# Description: Run the report-only UI audit and retain its unfiltered log as an artifact.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/ui-run-audit.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(npm tee)

main() {
    require_tools "$@"
    npm run ui-lint 2>&1 | tee "${AUDIT_LOG:?}" | filter_output || exit "$?"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
