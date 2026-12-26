#!/usr/bin/env bash
# Description: Build the release image once from the verified wheel artifact.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-build-image.sh

DEPENDENCIES=(docker python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"

main() {
    require_tools "$@"
    docker buildx build \
      --pull \
      --build-context "wheels=${WHEELS_DIR}" \
      --platform "${PLATFORM}" \
      --target runtime \
      --output type=docker,oci-mediatypes=true \
      --build-arg "APT_CACHE_DATE=${APT_CACHE_DATE}" \
      --build-arg "APP_VERSION=${VERSION}" \
      --build-arg "VCS_REF=${VCS_REF}" \
      --build-arg "BUILD_DATE=${BUILD_DATE}" \
      --build-arg "PYTHON_BASE=${PYTHON_BASE}" \
      --build-arg "ESSENTIA_REF=${ESSENTIA_REF}" \
      --build-arg "FFTW_VERSION=${FFTW_VERSION}" \
      --build-arg "FFTW_MD5=${FFTW_MD5}" \
      --build-arg "FFMPEG_RELEASE_URL=${FFMPEG_RELEASE_URL}" \
      --build-arg "FFMPEG_SERIES=${FFMPEG_SERIES}" \
      --build-arg "YTDLP_VERSION=${YTDLP_VERSION}" \
      --build-arg "YTDLP_EJS_VERSION=${YTDLP_EJS_VERSION}" \
      --build-arg "DENO_VERSION=${DENO_VERSION}" \
      --build-arg "WAVESURFER_VERSION=${WAVESURFER_VERSION}" \
      --cache-from "type=registry,ref=${IMAGE_NAME}:buildcache-${IMAGE_SUFFIX}" \
      --label "org.opencontainers.image.title=fetchly" \
      --label "org.opencontainers.image.description=Multi-platform video downloader with live dashboard, waveform trimming and BPM analysis" \
      --label "org.opencontainers.image.version=${VERSION}" \
      --label "org.opencontainers.image.revision=${VCS_REF}" \
      --label "org.opencontainers.image.created=${BUILD_DATE}" \
      --label "org.opencontainers.image.source=https://github.com/${SOURCE_REPOSITORY}" \
      -t "${TEST_IMAGE}" \
      -f docker/Dockerfile .
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
