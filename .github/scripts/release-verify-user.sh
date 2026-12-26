#!/usr/bin/env bash
# Description: Verify that the smoke-test container PID 1 belongs to appuser.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-verify-user.sh

DEPENDENCIES=(docker tail python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    local owner_uid
    owner_uid="$(docker exec "${CONTAINER_NAME}" stat -c '%u' /proc/1)"
    if [[ "$owner_uid" != "1000" ]]; then
        log error "PID 1 runs as uid ${owner_uid}, expected 1000 (appuser)"
        docker logs "${CONTAINER_NAME}" 2>&1 | tail -50 | filter_output || true
        exit 1
    fi
    log info "Container runs as appuser (uid 1000)"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
