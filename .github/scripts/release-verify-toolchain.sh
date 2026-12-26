#!/usr/bin/env bash
# Description: Verify the toolchain and build metadata seen through the runtime entrypoint.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-verify-toolchain.sh

DEPENDENCIES=(docker python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    # The entrypoint exports WAVESURFER_VERSION only into its child process, not the image environment.
    docker exec -i -e CI_TOOLKIT_PHASE=bootstrap -e EXPECTED_VERSION="${VERSION}" -e EXPECTED_BUILD_INFO="${VCS_REF}" \
      -e PYTHONPATH=/app "${CONTAINER_NAME}" /entrypoint.sh python /release-checks/release-probe-toolchain.py
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
