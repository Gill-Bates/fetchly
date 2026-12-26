#!/usr/bin/env bash
# Description: Install the UI application's required ffmpeg and yt-dlp runtime binaries.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/ui-install-runtime.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(sudo pip head cat)

main() {
    require_tools "$@"
    sudo apt-get update 2>&1 | filter_output || exit "$?"
    sudo apt-get install -y --no-install-recommends ffmpeg 2>&1 | filter_output || exit "$?"
    pip install yt-dlp 2>&1 | filter_output || exit "$?"
    ffmpeg -version 2>&1 | { head -1; cat >/dev/null; } | filter_output || exit "$?"
    yt-dlp --version 2>&1 | filter_output || exit "$?"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
