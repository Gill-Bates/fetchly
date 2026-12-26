#!/usr/bin/env bash
# Description: Reject compilers, build trees and wheel leftovers in the runtime image.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-verify-clean-image.sh

DEPENDENCIES=(docker python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    docker exec -i -e CI_TOOLKIT_PHASE=bootstrap "${CONTAINER_NAME}" bash -s <<'SH'
set -u
log() { python3 /release-checks/release-shell-output.py "$@"; }
bad=0
for tool in gcc cc g++ c++ make cmake git nasm pkg-config; do
    if command -v "$tool" >/dev/null 2>&1; then
        log error "build tool in image: $(command -v "$tool")"
        bad=1
    fi
done
for path in /src /wheels /opt/essentia-build /tmp/essentia-wheels /tmp/libs-wheels /venv/lib/python3.14/site-packages/essentia/include; do
    if [[ -e "$path" ]]; then
        log error "build leftover in image: ${path}"
        bad=1
    fi
done
leftovers="$(find /venv /app /tmp -xdev \( -name '*.whl' -o -name 'CMakeCache.txt' \) 2>/dev/null | head -20)"
if [[ -n "$leftovers" ]]; then
    log error "build leftovers in image: $leftovers"
    bad=1
fi
exit "$bad"
SH
    log info "no compiler, build tree or wheel leftovers"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
