#!/usr/bin/env bash
# Description: Record architecture-independent runtime versions for index admission.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-record-toolchain.sh

DEPENDENCIES=(docker mkdir python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    mkdir -p "$RUNNER_TEMP/toolchain"
    docker exec -i -e CI_TOOLKIT_PHASE=bootstrap -e PYTHONPATH=/app "${CONTAINER_NAME}" /entrypoint.sh python \
      /release-checks/release-record-versions.py > "$RUNNER_TEMP/toolchain/${IMAGE_SUFFIX}.txt"
    log info "=== ${ARCH} toolchain ==="
    filter_output < "$RUNNER_TEMP/toolchain/${IMAGE_SUFFIX}.txt"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
