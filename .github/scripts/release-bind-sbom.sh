#!/usr/bin/env bash
# Description: Bind checked SBOM evidence to the digest returned by the platform push.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-bind-sbom.sh

DEPENDENCIES=(python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    python3 .github/scripts/release_sbom.py bind --platform "$PLATFORM" \
      --sbom "$RUNNER_TEMP/release-sbom/sbom.cdx.json" --binding "$RUNNER_TEMP/release-sbom/binding.json" \
      --image-id "$(<"$RUNNER_TEMP/checked-image/image-id")" --digest-file "$RUNNER_TEMP/digests/${ARCH}"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
