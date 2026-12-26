#!/usr/bin/env bash
# Description: Prepare the platform SBOM from the complete checked-image scan.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-prepare-sbom.sh

DEPENDENCIES=(mkdir trivy python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    mkdir -p "$RUNNER_TEMP/release-sbom"
    trivy convert --format cyclonedx --output "$RUNNER_TEMP/release-sbom/sbom.cdx.json" "$RUNNER_TEMP/trivy-${IMAGE_SUFFIX}.json"
    python3 .github/scripts/release_sbom.py prepare --report "$RUNNER_TEMP/trivy-${IMAGE_SUFFIX}.json" \
      --sbom "$RUNNER_TEMP/release-sbom/sbom.cdx.json" --binding "$RUNNER_TEMP/release-sbom/binding.json" \
      --image-id "$IMAGE_ID" --platform "$PLATFORM"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
