#!/usr/bin/env bash
# Description: Push only the restored checked image and retain its returned platform digest.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-push-image.sh

DEPENDENCIES=(docker python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    python3 .github/scripts/release_publish.py push --ref "${IMAGE_NAME}:${VERSION}-${ARCH}" \
      --expect-id "$(<"$RUNNER_TEMP/checked-image/image-id")" --out "$RUNNER_TEMP/digests/${ARCH}"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
