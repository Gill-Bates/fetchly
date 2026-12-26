#!/usr/bin/env bash
# Description: Save the checked image and its identity with an archive checksum.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-save-image.sh

DEPENDENCIES=(docker mkdir sha256sum python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    mkdir -p "$RUNNER_TEMP/checked-image"
    docker image save "$IMAGE_ID" -o "$RUNNER_TEMP/checked-image/image.tar"
    printf '%s' "$IMAGE_ID" > "$RUNNER_TEMP/checked-image/image-id"
    (cd "$RUNNER_TEMP/checked-image" && sha256sum image.tar > SHA256SUMS)
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
