#!/usr/bin/env bash
# Description: Reclaim unused hosted-runner toolchains before the release image build.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-free-disk.sh

DEPENDENCIES=(df sudo rm python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    # The native build and image together approach a hosted runner's available disk space.
    log info "Before:"
    df -h /
    sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /usr/local/share/boost \
      "${AGENT_TOOLSDIRECTORY:-/opt/hostedtoolcache}" || true
    log info "After:"
    df -h /
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
    exit 0
fi
