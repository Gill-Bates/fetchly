#!/usr/bin/env bash
# Description: Provide shared release-shell provenance and neutralized log output.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-shell-common.sh

OUTPUT="${BASH_SOURCE[0]%/*}/release-shell-output.py"
python3 "$OUTPUT" header "${BASH_SOURCE[1]:-${BASH_SOURCE[0]}}"

usage() {
    log error "Usage: bash $0 (inputs from the release job environment; no arguments)"
    exit 1
}

log() { python3 "$OUTPUT" "$@"; }
filter_output() { python3 "$OUTPUT" filter; }

require_tools() {
    local tool
    [[ $# == 0 ]] || usage
    [[ "$OSTYPE" == linux* ]] || { log error "This release operation requires Linux"; exit 1; }
    for tool in "${DEPENDENCIES[@]}"; do
        command -v "$tool" >/dev/null || { log error "Required tool '$tool' is missing"; exit 1; }
    done
}
