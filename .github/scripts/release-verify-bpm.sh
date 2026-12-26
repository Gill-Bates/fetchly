#!/usr/bin/env bash
# Description: Verify the resolved Essentia revision and exercise BPM analysis.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-verify-bpm.sh

DEPENDENCIES=(docker python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    local actual
    actual="$(docker exec "${CONTAINER_NAME}" cat /venv/.essentia-commit)"
    log info "essentia commit: expected ${ESSENTIA_REF}, image carries ${actual}"
    if [[ "$actual" != "$ESSENTIA_REF" ]]; then
        log error "the image was not built from the resolved essentia commit"
        exit 1
    fi
    docker exec -i "${CONTAINER_NAME}" python - < docker/essentia_check.py
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
