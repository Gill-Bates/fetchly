#!/usr/bin/env bash
# Description: Start the checked image and wait for its in-container health endpoint.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-start-container.sh

DEPENDENCIES=(docker seq sleep python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    docker run -d --name "${CONTAINER_NAME}" --platform "${PLATFORM}" \
      -v "$PWD/.github/scripts:/release-checks:ro" \
      -e FETCHLY_SECRET_KEY="ci-smoke-test-key-not-for-production" \
      -e SPEEDTEST_ENABLED=false -e LOG_LEVEL="info" "$IMAGE_ID"
    log info "Waiting for in-container health endpoint..."
    # The existing window accommodates Gunicorn's initial torch and Essentia imports.
    local i
    for i in $(seq 1 120); do
        if [[ -z "$(docker ps -q -f name="${CONTAINER_NAME}")" ]]; then
            log error "Container exited during startup after ${i}s"
            show_logs
            exit 1
        fi
        if docker exec "${CONTAINER_NAME}" python -c \
          "import os, urllib.request as u; u.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/health', timeout=2)" \
          >/dev/null 2>&1; then
            log info "Health endpoint answered after ${i}s"
            exit 0
        fi
        sleep 1
    done
    log error "Health check timeout after 120s"
    show_logs
    docker ps -a -f name="${CONTAINER_NAME}"
    exit 1
}

show_logs() {
    docker logs "${CONTAINER_NAME}" 2>&1 | filter_output || log warning "Could not retrieve logs"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
fi
