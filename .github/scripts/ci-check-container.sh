#!/usr/bin/env bash
# Description: Verify the Docker build and Compose configuration without building or deploying the image.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/ci-check-container.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(docker)

main() {
    require_tools "$@"
    # The required FFmpeg URL is a linter input only; no build step fetches it.
    docker build --check --build-arg FFMPEG_RELEASE_URL=https://example.invalid/ffmpeg -f docker/Dockerfile . \
        2>&1 | filter_output || exit "$?"
    FETCHLY_SECRET_KEY=ci-placeholder docker compose -f docker/docker-compose.yml config --quiet \
        2>&1 | filter_output || exit "$?"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
