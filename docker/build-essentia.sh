#!/usr/bin/env bash
#
# docker/build-essentia.sh
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

# Purpose: Build a CPU-only essentia wheel from the current upstream master.
# Usage:   build-essentia.sh [OUTPUT_DIR]   (default /wheels; TARGETARCH=amd64|arm64)
#          build-essentia.sh resolve-fftw   (prints fftw_version= and fftw_md5=)
# Env:     ESSENTIA_REF  full commit SHA; CI sets it once per release so every
#          architecture builds the same revision. Unset: resolve master now.
#          FFTW_VERSION, FFTW_MD5  newest stable FFTW 3.x and its tarball MD5,
#          resolved once per release the same way. Unset: resolve from fftw.org.
# Output:  one essentia-*.whl in OUTPUT_DIR; the commit and the checks are printed.
#
# Fetchly needs MonoLoader and RhythmExtractor2013 only, so just FFTW, an
# audio-only static ffmpeg, libsamplerate and Eigen are built. Upstream's
# build_3rdparty_static_debian.sh is not run: it also builds taglib, yaml and
# chromaprint, and since 33108c70 onnxruntime with CUDA. Missing libraries make
# waf drop the dependent algorithms (see check_cfg in src/wscript).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly SCRIPT_DIR
readonly REPO_URL="${ESSENTIA_REPO:-https://github.com/MTG/essentia.git}"
readonly FFTW_BASE_URL="${FFTW_BASE_URL:-https://www.fftw.org}"
DEPENDENCIES=(curl git python pip realpath mktemp tar md5sum make nproc)
WORK_DIR=
SRC_DIR=
VERIFY_VENV=

usage() {
    printf '%s\n' 'Usage: build-essentia.sh [OUTPUT_DIR|resolve-fftw|--help]' \
        'Build and verify a CPU-only wheel (default output: /wheels).' \
        'Dependencies: curl git python pip realpath mktemp tar md5sum make nproc.' \
        'Example: TARGETARCH=amd64 build-essentia.sh /wheels'
}

cleanup() {
    local status=$?
    if [[ -n "${WORK_DIR}" ]]; then
        rm -rf -- "${WORK_DIR}"
    fi
    return "${status}"
}

die() {
    echo "build-essentia: $*" >&2
    exit 1
}

fftw_fetch() {
    curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 "$@"
}
# stdin: fftw.org/download.html; the page lists only stable releases.
fftw_newest_version() {
    local newest
    newest="$(grep -oE 'fftw-3\.[0-9]+\.[0-9]+\.tar\.gz' | sed -e 's/^fftw-//' -e 's/\.tar\.gz$//' | sort -uV | tail -n 1)" ||
        die "no FFTW 3.x release found on ${FFTW_BASE_URL}/download.html"
    [[ "${newest}" =~ ^3\.[0-9]+\.[0-9]+$ ]] || die "no FFTW 3.x release found on ${FFTW_BASE_URL}/download.html"
    printf '%s' "${newest}"
}
# stdin: the "<md5>  <file>" line fftw.org publishes next to each tarball.
fftw_checksum() {
    local file="$1" sum name
    read -r sum name || true
    [[ "${sum}" =~ ^[0-9a-f]{32}$ && "${name#\*}" == "${file}" ]] || die "unexpected checksum line for ${file}"
    printf '%s' "${sum}"
}
resolve_fftw() {
    local version="${FFTW_VERSION:-}" md5="${FFTW_MD5:-}"
    if [[ -z "${version}" ]]; then
        version="$(fftw_fetch "${FFTW_BASE_URL}/download.html" | fftw_newest_version)"
    fi
    [[ "${version}" =~ ^3\.[0-9]+\.[0-9]+$ ]] || die "FFTW_VERSION must look like 3.3.11, got '${version}'"
    if [[ -z "${md5}" ]]; then
        md5="$(fftw_fetch "${FFTW_BASE_URL}/fftw-${version}.tar.gz.md5sum" | fftw_checksum "fftw-${version}.tar.gz")"
    fi
    [[ "${md5}" =~ ^[0-9a-f]{32}$ ]] || die "FFTW_MD5 must be 32 lowercase hex digits, got '${md5}'"
    printf 'fftw_version=%s\nfftw_md5=%s\n' "${version}" "${md5}"
}
# Replaces upstream's build_fftw3.sh, which downloads over plain http unchecked.
build_fftw() {
    local simd="$1" resolved version md5 name tmp
    resolved="$(resolve_fftw)"
    version="$(sed -n 's/^fftw_version=//p' <<<"${resolved}")"
    md5="$(sed -n 's/^fftw_md5=//p' <<<"${resolved}")"
    name="fftw-${version}"
    tmp="$(mktemp -d "${WORK_DIR}/fftw.XXXXXX")"
    echo "fftw: ${name} md5 ${md5}"
    fftw_fetch -o "${tmp}/${name}.tar.gz" "${FFTW_BASE_URL}/${name}.tar.gz"
    (cd "${tmp}" && printf '%s  %s.tar.gz\n' "${md5}" "${name}" | md5sum -c --quiet -) ||
        die "${name}.tar.gz does not match its published MD5"
    tar -xf "${tmp}/${name}.tar.gz" -C "${tmp}"
    # build_config.sh supplies PREFIX and SHARED_OR_STATIC, as upstream's script does.
    bash -c '. ../build_config.sh >/dev/null && cd "$1" &&
        CPPFLAGS=-fPIC ./configure --prefix="${PREFIX}" --enable-float "$2" ${SHARED_OR_STATIC} &&
        make && make install' _ "${tmp}/${name}" "${simd}"
}
resolve_ref() {
    local ref="${ESSENTIA_REF:-}"
    if [[ -z "${ref}" ]]; then
        ref="$(git ls-remote "${REPO_URL}" refs/heads/master | cut -f1)"
    fi
    [[ "${ref}" =~ ^[0-9a-f]{40}$ ]] || die "could not resolve a 40-hex essentia commit, got '${ref}'"
    printf '%s' "${ref}"
}

fetch_source() {
    local ref="$1" head
    git clone --quiet --filter=blob:none "${REPO_URL}" "${SRC_DIR}"
    git -C "${SRC_DIR}" checkout --quiet --detach "${ref}"
    head="$(git -C "${SRC_DIR}" rev-parse HEAD)"
    [[ "${head}" == "${ref}" ]] || die "checked out ${head}, expected ${ref}"
    echo "essentia commit: ${head} ($(git -C "${SRC_DIR}" describe --always --tags))"
}

build_static_deps() {
    local simd
    case "${TARGETARCH:?TARGETARCH must be amd64 or arm64}" in
        amd64) simd=--enable-sse2 ;;
        arm64) simd=--enable-neon ;;
        *) die "unsupported TARGETARCH: ${TARGETARCH}" ;;
    esac
    cd "${SRC_DIR}/packaging/debian_3rdparty"
    if [[ "${TARGETARCH}" == "arm64" ]]; then
        # FFTW's bundled config.guess does not know this aarch64 host.
        printf 'ac_cv_build=aarch64-unknown-linux-gnu\nac_cv_host=aarch64-unknown-linux-gnu\n' > "${WORK_DIR}/config.site"
        export CONFIG_SITE="${WORK_DIR}/config.site"
    fi
    MAKEFLAGS="-j$(nproc)"
    export MAKEFLAGS
    ./build_eigen3.sh
    # Upstream's FFTW 3.3.2 predates aarch64; both arches build the same newest 3.x.
    build_fftw "${simd}"
    ./build_ffmpeg.sh --no-muxers
    ./build_libsamplerate.sh
}

build_wheel() {
    local out="$1"
    mkdir -p "${out}"
    cd "${SRC_DIR}"
    MAKEFLAGS="-j$(nproc)"
    export MAKEFLAGS
    ESSENTIA_WHEEL_SKIP_3RDPARTY=1 pip wheel --no-cache-dir --no-deps -w "${out}" .
    shopt -s nullglob
    local built=("${out}"/essentia-*.whl)
    (( ${#built[@]} == 1 )) || die "expected exactly one essentia wheel, got: ${built[*]:-none}"
    git -C "${SRC_DIR}" rev-parse HEAD > "${out}/essentia.commit"
    echo "built $(basename "${built[0]}") from $(<"${out}/essentia.commit")"
}

verify_wheel() {
    local out="$1" venv="${VERIFY_VENV}"
    python -m venv "${venv}"
    # setup.py declares no runtime requirements, but essentia/common.py imports both.
    "${venv}/bin/pip" install --quiet --no-cache-dir numpy six
    "${venv}/bin/pip" install --quiet --no-cache-dir --no-deps "${out}"/essentia-*.whl
    "${venv}/bin/python" "${SCRIPT_DIR}/essentia_check.py"
}

main() {
    if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
        usage
        return
    fi
    (( $# <= 1 )) || die 'expected at most one argument'
    local dep
    for dep in "${DEPENDENCIES[@]}"; do
        command -v "${dep}" >/dev/null || die "missing dependency: ${dep}"
    done
    if [[ "${1:-}" == "resolve-fftw" ]]; then
        resolve_fftw
        return
    fi
    local out ref
    # Never delete or reuse caller-owned paths; TMPDIR selects the private scratch parent.
    [[ -z "${ESSENTIA_SRC:-}" && -z "${ESSENTIA_VERIFY_VENV:-}" ]] || \
        die 'ESSENTIA_SRC and ESSENTIA_VERIFY_VENV are unsafe overrides; select the scratch parent with TMPDIR'
    trap cleanup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/essentia-build.XXXXXX")"
    SRC_DIR="${WORK_DIR}/source"
    VERIFY_VENV="${WORK_DIR}/verify"
    out="$(realpath -m "${1:-/wheels}")"
    ref="$(resolve_ref)"
    echo "essentia ref: ${ref} [${TARGETARCH:-unset}]"
    fetch_source "${ref}"
    build_static_deps
    build_wheel "${out}"
    verify_wheel "${out}"
    echo "essentia ${ref} built and verified"
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    main "$@"
fi
