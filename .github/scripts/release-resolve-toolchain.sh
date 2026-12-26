#!/usr/bin/env bash
# Description: Resolve one rolling toolchain for every release architecture.

# Author: Gill-Bates

# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/release-resolve-toolchain.sh

DEPENDENCIES=(git curl jq sed wc cut awk sort comm tail mktemp rm python3)
# shellcheck source=.github/scripts/release-shell-common.sh
source "${BASH_SOURCE[0]%/*}/release-shell-common.sh"
scratch=""

main() {
    require_tools "$@"
    trap cleanup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    scratch="$(mktemp -d)"
    resolve_native
    resolve_ffmpeg
    resolve_public
    write_versions
}

resolve_native() {
    python_base="$(sed -n 's/^ARG PYTHON_BASE=\(python:3\.14-slim@sha256:[0-9a-f]\{64\}\)$/\1/p' docker/Dockerfile)"
    [[ "$(wc -l <<<"$python_base")" == 1 && -n "$python_base" ]] \
      || { log error "docker/Dockerfile pins no single PYTHON_BASE digest"; exit 1; }
    essentia_ref="$(git ls-remote https://github.com/MTG/essentia.git refs/heads/master | cut -f1)"
    [[ "$essentia_ref" =~ ^[0-9a-f]{40}$ ]] \
      || { log error "could not resolve essentia master (got '${essentia_ref}')"; exit 1; }
    fftw="$(docker/build-essentia.sh resolve-fftw)"
    fftw_version="$(sed -n 's/^fftw_version=//p' <<<"$fftw")"
    fftw_md5="$(sed -n 's/^fftw_md5=//p' <<<"$fftw")"
}

series_for() {
    awk '{print $2}' "$scratch/checksums.sha256" \
      | sed -n "s/^ffmpeg-n.*-$1-gpl-\([0-9][0-9.]*\)\.tar\.xz$/\1/p" | sort -u
}

resolve_ffmpeg() {
    ffmpeg_release_base="https://github.com/BtbN/FFmpeg-Builds/releases/download"
    ffmpeg_release_url=""
    ffmpeg_series=""
    local release_tag
    while read -r release_tag; do
        if ! curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 \
          -o "$scratch/checksums.sha256" "${ffmpeg_release_base}/${release_tag}/checksums.sha256"; then
            log info "${release_tag}: no checksums.sha256, skipping"
            continue
        fi
        # Dated autobuilds qualify only when the same stable series exists for both architectures.
        ffmpeg_series="$(comm -12 <(series_for linux64) <(series_for linuxarm64) | sort -V | tail -n 1)"
        if [[ -z "$ffmpeg_series" ]]; then
            log info "${release_tag}: no stable series built for both architectures, skipping"
            continue
        fi
        ffmpeg_release_url="${ffmpeg_release_base}/${release_tag}"
        break
    done < <(
        curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 \
          -H "Authorization: Bearer ${GITHUB_TOKEN}" -H 'X-GitHub-Api-Version: 2022-11-28' \
          'https://api.github.com/repos/BtbN/FFmpeg-Builds/releases?per_page=20' \
          | jq -r '.[] | select(.draft == false) | .tag_name | select(startswith("autobuild-"))'
    )
    [[ -n "$ffmpeg_release_url" ]] || { log error "no usable BtbN autobuild release found"; exit 1; }
}

resolve_public() {
    ytdlp_version="$(curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 \
      https://pypi.org/pypi/yt-dlp/json | jq -r '.info.version')"
    ytdlp_ejs_version="$(curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 \
      https://pypi.org/pypi/yt-dlp-ejs/json | jq -r '.info.version')"
    local v
    for v in "$ytdlp_version" "$ytdlp_ejs_version"; do
        [[ "$v" =~ ^[0-9]+(\.[0-9]+)*((a|b|rc)[0-9]+)?(\.post[0-9]+)?(\.dev[0-9]+)?$ ]] \
          || { log error "could not resolve a yt-dlp / yt-dlp-ejs version from PyPI"; exit 1; }
    done
    deno_version="$(curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 https://dl.deno.land/release-latest.txt)"
    [[ "$deno_version" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] \
      || { log error "could not resolve the latest deno release"; exit 1; }
    wavesurfer_version="$(curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 \
      https://registry.npmjs.org/wavesurfer.js/latest | jq -r '.version')"
    [[ "$wavesurfer_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] \
      || { log error "could not resolve the latest wavesurfer.js release (got '${wavesurfer_version}')"; exit 1; }
}

write_versions() {
    {
        [[ "$fftw_version" =~ ^3\.[0-9]+\.[0-9]+$ && "$fftw_md5" =~ ^[0-9a-f]{32}$ ]]
        [[ "$ffmpeg_release_url" =~ ^https://github\.com/BtbN/FFmpeg-Builds/releases/download/autobuild-[0-9-]+$ ]]
        [[ "$ffmpeg_series" =~ ^[0-9]+(\.[0-9]+)*$ ]]
        echo "python_base=${python_base}"
        echo "essentia_ref=${essentia_ref}"
        echo "fftw_version=${fftw_version}"
        echo "fftw_md5=${fftw_md5}"
        echo "ffmpeg_release_url=${ffmpeg_release_url}"
        echo "ffmpeg_series=${ffmpeg_series}"
        echo "ytdlp_version=${ytdlp_version}"
        echo "ytdlp_ejs_version=${ytdlp_ejs_version}"
        echo "deno_version=${deno_version}"
        echo "wavesurfer_version=${wavesurfer_version}"
    } >> "$GITHUB_OUTPUT"
    log info "Resolved once for every architecture:"
    log info "python base: ${python_base}; essentia: ${essentia_ref}"
    log info "fftw: ${fftw_version} (md5 ${fftw_md5}); ffmpeg: n${ffmpeg_series} from ${ffmpeg_release_url}"
    log info "yt-dlp: ${ytdlp_version}; yt-dlp-ejs: ${ytdlp_ejs_version}"
    log info "deno: ${deno_version}; wavesurfer: ${wavesurfer_version}"
}

cleanup() {
    local status=$?
    if [[ -n "$scratch" ]]; then
        rm -rf -- "$scratch" || log warning "Could not remove toolchain scratch directory"
    fi
    return "$status"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    main "$@"
    exit 0
fi
