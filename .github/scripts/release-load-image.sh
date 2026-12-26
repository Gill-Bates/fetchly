#!/usr/bin/env bash
# Description: Verify the saved image archive and restore exactly the checked identity.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-load-image.sh

DEPENDENCIES=(docker sha256sum python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    (cd "$RUNNER_TEMP/checked-image" && sha256sum --check SHA256SUMS)
    docker image load -i "$RUNNER_TEMP/checked-image/image.tar"
    local image_id
    image_id="$(<"$RUNNER_TEMP/checked-image/image-id")"
    [[ "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]
    [[ "$(docker image inspect --format '{{.Id}}' "$image_id")" == "$image_id" ]]
    docker tag "$image_id" "${IMAGE_NAME}:${VERSION}-${ARCH}"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
