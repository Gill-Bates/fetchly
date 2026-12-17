# syntax=docker/dockerfile:1

ARG PYTHON_BASE=python:3.14-slim
ARG VCS_REF=dev
# APT cache invalidation: pass --build-arg APT_CACHE_DATE="$(date -u +%Y-%m-%d)"
# to refresh apt packages daily (prevents using stale cached layers).
#
# A global ARG is only visible to the stages that redeclare it, so every stage
# that references it below carries its own `ARG APT_CACHE_DATE` - without that
# line the value passed on the command line reaches nothing.
ARG APT_CACHE_DATE=""

FROM ${PYTHON_BASE} AS ffmpeg

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Redeclared from the global scope above; inherits the value passed to
# --build-arg. Without this line the RUN below expands it to nothing.
ARG APT_CACHE_DATE
ARG TARGETARCH
# Empty picks the newest stable series the release carries; set it to e.g. 9.0
# to hold one. Only release-branch tarballs qualify:
# 'ffmpeg-n<version>-<arch>-<variant>-<series>.tar.xz'. The <version> field
# reads 'n9.0-latest' in the rolling release and 'n9.0.1-11-ge47273f4d9' in a
# dated autobuild, so the selection below keys on the trailing series field
# instead - the nightly master builds carry none, and the '-shared-' variants
# no digits there, so neither can be selected by accident.
ARG FFMPEG_SERIES=
ARG FFMPEG_VARIANT=gpl
# BtbN's 'latest' release is a rolling tag: its assets are replaced by every
# nightly rebuild, so two architecture builds minutes apart can download two
# different ffmpeg builds under the same file name. The release workflow
# therefore resolves the newest dated autobuild-* release - whose assets are
# immutable - and passes it here, so both architectures extract the same binary.
# Upstream dropped the rolling 'latest' release, so there is no default: pass it.
ARG FFMPEG_RELEASE_URL

COPY docker/apt-no-distro-media.pref /etc/apt/preferences.d/no-distro-media

RUN echo "APT cache: ${APT_CACHE_DATE}" && \
    apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    curl \
    xz-utils \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ADD ${FFMPEG_RELEASE_URL:?FFMPEG_RELEASE_URL-is-required-see-setup.conf}/checksums.sha256 /tmp/checksums.sha256

RUN set -euo pipefail; \
    : "${TARGETARCH:?must be provided by BuildKit - build with DOCKER_BUILDKIT=1 or docker buildx}"; \
    case "${TARGETARCH}" in \
        amd64) ffmpeg_arch=linux64 ;; \
        arm64) ffmpeg_arch=linuxarm64 ;; \
        *) echo "unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    case "${FFMPEG_VARIANT}" in \
        gpl|lgpl) ;; \
        *) echo "FFMPEG_VARIANT must be gpl or lgpl (statically linked), got: ${FFMPEG_VARIANT}" >&2; exit 1 ;; \
    esac; \
    candidates="$(awk '{print $2}' /tmp/checksums.sha256 \
        | sed -n "s/^\(ffmpeg-n.*-${ffmpeg_arch}-${FFMPEG_VARIANT}-\([0-9][0-9.]*\)\.tar\.xz\)$/\2 \1/p" \
        | sort -V)"; \
    if [[ -n "${FFMPEG_SERIES}" ]]; then \
        tarball="$(awk -v want="${FFMPEG_SERIES}" '$1 == want { print $2 }' <<< "${candidates}" | tail -n 1)"; \
    else \
        tarball="$(tail -n 1 <<< "${candidates}" | awk '{print $2}')"; \
    fi; \
    if [[ -z "${tarball}" ]]; then \
        echo "no stable ffmpeg build for ${ffmpeg_arch}/${FFMPEG_VARIANT}${FFMPEG_SERIES:+ series n${FFMPEG_SERIES}} in ${FFMPEG_RELEASE_URL}" >&2; \
        exit 1; \
    fi; \
    echo "Selected stable ffmpeg build: ${tarball}"; \
    cd /tmp; \
    curl --proto '=https' --tlsv1.2 -L --no-progress-meter "${FFMPEG_RELEASE_URL}/${tarball}" \
        --fail --retry 5 --retry-delay 2 --connect-timeout 5 --max-time 300 -o "${tarball}"; \
    checksum_line="$(awk -v f="${tarball}" '$2 == f' /tmp/checksums.sha256)"; \
    [[ "$(printf '%s\n' "${checksum_line}" | grep -c .)" -eq 1 ]] || \
        { echo "expected exactly one checksum entry for ${tarball}" >&2; exit 1; }; \
    printf '%s\n' "${checksum_line}" | sha256sum -c -; \
    mkdir -p /opt/ffmpeg/bin; \
    tar -xJf "${tarball}" -C /opt/ffmpeg/bin --strip-components=2 \
        --wildcards '*/bin/ffmpeg' '*/bin/ffprobe'; \
    rm -f "${tarball}" /tmp/checksums.sha256; \
    /opt/ffmpeg/bin/ffmpeg -version | head -n 1; \
    /opt/ffmpeg/bin/ffprobe -version | head -n 1

FROM ${PYTHON_BASE} AS essentia
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
ARG TARGETARCH
COPY docker/apt-no-distro-media.pref /etc/apt/preferences.d/no-distro-media
# Build tooling only; none of it ships. Deliberately not keyed on APT_CACHE_DATE,
# so the expensive build below is invalidated by ESSENTIA_REF, not by a daily date.
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    cmake \
    curl \
    git \
    nasm \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*
COPY docker/build-essentia.sh docker/essentia_check.py /opt/essentia-build/
# CI resolves upstream master once per release and passes it here, so every
# architecture builds one revision and a new SHA invalidates the layer below.
# Empty (local builds): the script resolves master itself and the layer is cached.
# FFTW_VERSION and FFTW_MD5 work the same way for the newest stable FFTW 3.x.
ARG ESSENTIA_REF=""
ARG FFTW_VERSION=""
ARG FFTW_MD5=""
RUN : "${TARGETARCH:?must be provided by BuildKit - build with DOCKER_BUILDKIT=1 or docker buildx}" && \
    /opt/essentia-build/build-essentia.sh /wheels

FROM ${PYTHON_BASE} AS libs

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ARG APT_CACHE_DATE

# The private gillbates-* packages compile C extensions. They build here, in
# parallel with the ffmpeg and essentia stages, instead of one after another in
# the builder once essentia is done. Only the wheels leave this stage; the
# token and git stay behind.
RUN echo "APT cache: ${APT_CACHE_DATE}" && \
    apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY pyproject.toml ./
COPY docker/check_private_packages.py /opt/check_private_packages.py

# The packages come from the private Gill-Bates/python-libraries repository by
# git tag. The token is a BuildKit secret
# (`--secret id=python_libraries_token,env=RELEASE_TOKEN`), never ARG or ENV; a
# credential helper scoped to that repository hands it to git for this RUN only.
# --no-deps: the builder resolves their dependencies together with the rest of
# the manifest, against the release constraints. The allowlist check below fails
# the build before anything leaves this stage, and so before any layer reaches
# the exported registry cache.
RUN --mount=type=secret,id=python_libraries_token,required=true \
    set -euo pipefail; \
    export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_COUNT=2 \
        GIT_CONFIG_KEY_0=credential.https://github.com/Gill-Bates/python-libraries.git.helper \
        GIT_CONFIG_VALUE_0='!f() { echo username=x-access-token; echo "password=$(cat /run/secrets/python_libraries_token)"; }; f' \
        GIT_CONFIG_KEY_1=credential.useHttpPath GIT_CONFIG_VALUE_1=true; \
    python -c 'import tomllib; print("\n".join(r for r in tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"] if r.lower().startswith("gillbates-")))' \
        > /tmp/private-requirements.txt; \
    expected="$(wc -l < /tmp/private-requirements.txt)"; \
    (( expected > 0 )) || { echo "pyproject.toml lists no gillbates-* requirement" >&2; exit 1; }; \
    tr '\n' '\0' < /tmp/private-requirements.txt \
        | xargs -0 -n1 -P"$expected" pip wheel --no-cache-dir --no-deps --wheel-dir /wheels; \
    built="$(find /wheels -name 'gillbates_*.whl' | wc -l)"; \
    (( built == expected )) || { echo "built ${built} gillbates wheels, expected ${expected}" >&2; exit 1; }; \
    python /opt/check_private_packages.py --require-stripped wheels /wheels; \
    rm -f /tmp/private-requirements.txt

FROM ${PYTHON_BASE} AS builder

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ARG APT_CACHE_DATE
ARG TARGETARCH

# ca-certificates is the one package here that matters to what ships: every
# download below (PyPI, the torch index, unpkg, the deno release) validates TLS
# against it, so it is upgraded with the rest rather than taken as the base
# image froze it. update, upgrade, install and cleanup stay in one layer.
RUN echo "APT cache: ${APT_CACHE_DATE}" && \
    apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    build-essential \
    unzip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

ENV VIRTUAL_ENV=/venv \
    PATH="/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1

# pyproject.toml is the single dependency manifest (it replaced
# requirements.txt). Only the [project] dependencies are materialised below -
# the project itself is never installed, so this layer stays cached across
# source-only changes the way the old requirements.txt layer did.
#
# constraints.txt is optional and never committed: the release workflow resolves
# the whole transitive dependency set once, for both target platforms, and drops
# the result into the build context of every architecture job. The direct
# dependencies are pinned in pyproject.toml, so this file only fixes the
# transitive ones: it is what makes two builds started minutes apart install
# the same versions - and, because it sits in the same layer as the manifest,
# what makes their layer caches invalidate together. Without it - a plain local
# `docker build` - pip resolves the newest transitive set itself.
COPY pyproject.toml constraints*.txt ./

COPY --from=essentia /wheels /tmp/essentia-wheels

# beat-this depends on torch and torchaudio; from PyPI both resolve to the CUDA
# build and the image grows by several gigabytes for GPU code that never runs.
#
# Used as --index-url for those two packages alone, not as --extra-index-url for
# the whole manifest: pip has no index priority: every index it is given is one
# flat namespace it picks the highest version from, so an --extra-index-url
# covering the full install lets any name on this host outrank the PyPI release
# of the same name. That is not hypothetical for this host - it also serves
# jinja2, numpy, sympy, filelock, fsspec and setuptools. --no-deps keeps the
# exclusive index down to the two wheels that actually have to come from here;
# torch's own dependencies are ordinary PyPI packages and are resolved as such
# by the manifest install below. The two requirement strings, version included,
# are taken from pyproject.toml in the RUN below; this file carries no version.
#
# pyproject.toml's [[tool.uv.index]] pytorch-cpu / [tool.uv.sources] pair states
# the same split for whoever resolves the manifest - the release workflow does,
# and hands the result to this stage as constraints.txt.
ENV TORCH_CPU_INDEX=https://download.pytorch.org/whl/cpu

# essentia is the one dependency pip never resolves here, and the explicit
# exception to the pyproject.toml pins: the wheel comes from the essentia stage
# (upstream master, one ESSENTIA_REF per release for all architectures) and is
# installed first. Its requirement line is then dropped, so pip cannot pull the
# PyPI wheel over it.
#
# A missing wheel is a hard error, not a fallback to PyPI: falling back is
# exactly how the two architectures would silently drift apart again.
#
# The gillbates-* packages arrive as wheels bind-mounted from the libs stage (private git
# tags, built in parallel with essentia); their requirement lines are dropped
# below so pip cannot fetch them from git again, and the wheels are installed
# in the same resolution as the rest of the manifest. pip compiles bytecode for
# their stubs even with PYTHONDONTWRITEBYTECODE; it is removed again right after
# the install, because the allowlist and the public cache scan treat it as a leak.
RUN --mount=type=bind,from=libs,source=/wheels,target=/tmp/libs-wheels \
    set -euo pipefail; \
    python -m venv "$VIRTUAL_ENV"; \
    pinned=(); \
    if [[ -f constraints.txt ]]; then \
        echo "Installing against the versions resolved once for this release:"; \
        cat constraints.txt; \
        pinned=(--constraint constraints.txt); \
    else \
        echo "No constraints.txt in the build context - resolving the newest set here"; \
    fi; \
    pip install --upgrade "${pinned[@]}" pip; \
    shopt -s nullglob; \
    essentia_wheels=(/tmp/essentia-wheels/essentia-*.whl); \
    (( ${#essentia_wheels[@]} > 0 )) || \
        { echo "no essentia wheel came from the essentia stage - it must build on every architecture" >&2; exit 1; }; \
    [[ -s /tmp/essentia-wheels/essentia.commit ]] || \
        { echo "essentia stage did not record the built commit" >&2; exit 1; }; \
    cp /tmp/essentia-wheels/essentia.commit "$VIRTUAL_ENV/.essentia-commit"; \
    echo "Installing locally built essentia: ${essentia_wheels[*]}"; \
    pip install --no-cache-dir "${pinned[@]}" "${essentia_wheels[@]}"; \
    python -c 'import tomllib; print("\n".join(tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"]))' \
        > /tmp/requirements.txt; \
    echo "essentia: keeping the locally built version, dropping its requirement"; \
    sed -ri '/^essentia([[:space:]]*[<>=!~].*)?$/d' /tmp/requirements.txt; \
    ! grep -qi '^essentia' /tmp/requirements.txt || \
        { echo "essentia requirement survived the drop - pip would overwrite the local build" >&2; exit 1; }; \
    sed -ri '/^gillbates-/Id' /tmp/requirements.txt; \
    ! grep -qi '^gillbates-' /tmp/requirements.txt || \
        { echo "a gillbates requirement survived the drop - pip would fetch it from git again" >&2; exit 1; }; \
    libs_wheels=(/tmp/libs-wheels/gillbates_*.whl); \
    (( ${#libs_wheels[@]} > 0 )) || \
        { echo "no gillbates wheel came from the libs stage" >&2; exit 1; }; \
    cat /tmp/requirements.txt; \
    mapfile -t torch_specs < <(grep -iE '^(torch|torchaudio)([[:space:]]*[<>=!~;@[].*)?$' /tmp/requirements.txt); \
    (( ${#torch_specs[@]} == 2 )) || \
        { echo "expected exactly one torch and one torchaudio requirement in pyproject.toml, got: ${torch_specs[*]}" >&2; exit 1; }; \
    echo "Installing ${torch_specs[*]} from ${TORCH_CPU_INDEX}"; \
    pip install --no-cache-dir --index-url "$TORCH_CPU_INDEX" --no-deps \
        "${pinned[@]}" "${torch_specs[@]}"; \
    echo "Installing prebuilt: ${libs_wheels[*]}"; \
    pip install --no-cache-dir "${pinned[@]}" -r /tmp/requirements.txt "${libs_wheels[@]}"; \
    find "$VIRTUAL_ENV" -type d -name __pycache__ -path '*/gillbates_*' -prune -exec rm -rf {} +; \
    rm -f /tmp/requirements.txt; \
    rm -rf /tmp/essentia-wheels; \
    python -c 'import gillbates_country_flags, gillbates_geoip, gillbates_lalal, gillbates_logging, gillbates_shutdown_handler'; \
    python -c "from gillbates_lalal import LalalClient, LalalError, LalalUnavailableError, StemType, parse_minutes_left; LalalClient('build-test', max_download_bytes=lambda: 1024); assert parse_minutes_left({'minutes_left': 1.5}) == 1.5 and parse_minutes_left({'minutes_left': 0}) == 0.0; assert StemType.VOCALS.value == 'vocals'; assert issubclass(LalalUnavailableError, LalalError)"; \
    python -c 'import torch; assert torch.version.cuda is None, f"CUDA build selected: {torch.version.cuda}"; print("torch", torch.__version__, "(cpu)")'

# Bare versions ('2026.1.1'), not specifiers: empty means "whatever PyPI serves
# today", which is the default and what the release workflow overrides with the
# version it resolved once for every architecture. The specifier is built below
# rather than pasted in by the caller, because a value that already carried its
# own '==' used to concatenate into 'yt-dlp===1.2.3' - PEP 440 arbitrary
# equality, which is valid enough that pip accepts it and builds on silently.
ARG YTDLP_VERSION=""
ARG YTDLP_EJS_VERSION=""
ADD https://pypi.org/pypi/yt-dlp/json /tmp/yt-dlp-pypi.json
ADD https://pypi.org/pypi/yt-dlp-ejs/json /tmp/yt-dlp-ejs-pypi.json
RUN set -euo pipefail; \
    specifier_chars='^[=<>!~]'; \
    for arg in YTDLP_VERSION YTDLP_EJS_VERSION; do \
        if [[ "${!arg}" =~ $specifier_chars ]]; then \
            echo "${arg} takes a bare version like 2026.1.1, not '${!arg}'" >&2; \
            exit 1; \
        fi; \
    done; \
    pip install --no-cache-dir --upgrade \
        "yt-dlp${YTDLP_VERSION:+==${YTDLP_VERSION}}" \
        "yt-dlp-ejs${YTDLP_EJS_VERSION:+==${YTDLP_EJS_VERSION}}"; \
    rm -f /tmp/yt-dlp-pypi.json /tmp/yt-dlp-ejs-pypi.json; \
    yt-dlp --version

# torch/include holds the C++ headers torch.utils.cpp_extension compiles
# against. fetchly only runs inference (beat-this), so nothing in the image
# builds an extension and the headers are dead weight - but that is the trade:
# a dependency that JIT-compiles a custom op would need them back.
RUN set -euo pipefail; \
    site_packages="$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"; \
    python -m pip check; \
    find "$VIRTUAL_ENV" -type d -name __pycache__ -prune -exec rm -rf '{}' +; \
    find "$site_packages" -depth -type d \( -name test -o -name tests \) -exec rm -rf '{}' +; \
    rm -rf "$site_packages/torch/include"; \
    find "$site_packages/torch/bin" -maxdepth 1 -type f \
        \( -name 'test*' -o -name '*Test' -o -name 'protoc*' \) -delete; \
    test -x "$site_packages/torch/bin/torch_shm_manager"

ARG DENO_VERSION=""
ADD https://dl.deno.land/release-latest.txt /tmp/deno-release-latest.txt
RUN set -euo pipefail; \
    : "${TARGETARCH:?must be provided by BuildKit - build with DOCKER_BUILDKIT=1 or docker buildx}"; \
    case "${TARGETARCH}" in \
        amd64) deno_arch=x86_64-unknown-linux-gnu ;; \
        arm64) deno_arch=aarch64-unknown-linux-gnu ;; \
        *) echo "unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    tag="${DENO_VERSION:-$(tr -d " \t\r\n" < /tmp/deno-release-latest.txt)}"; \
    [[ -n "${tag}" ]] || { echo "empty deno release tag" >&2; exit 1; }; \
    base="https://github.com/denoland/deno/releases/download/${tag}"; \
    archive="deno-${deno_arch}.zip"; \
    curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 \
        --connect-timeout 5 --max-time 300 -o "/tmp/${archive}" "${base}/${archive}"; \
    curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 \
        --connect-timeout 5 --max-time 60 -o /tmp/deno.sha256sum "${base}/${archive}.sha256sum"; \
    (cd /tmp && sha256sum -c deno.sha256sum); \
    unzip -q "/tmp/${archive}" -d /usr/local/bin; \
    chmod 755 /usr/local/bin/deno; \
    rm -f "/tmp/${archive}" /tmp/deno.sha256sum /tmp/deno-release-latest.txt; \
    deno --version

# WaveSurfer is fetched here at build time, deliberately unpinned ("latest is
# greatest"): the newest release reaches every build with no manual bump. It is
# same-origin JavaScript served under script-src 'self', fetched over TLS from
# unpkg with no checksum - an accepted trade for staying current (see
# "Vendoring WaveSurfer" in docker/AGENTS.md).
# unpkg's @latest alias redirects package.json to the resolved version;
# that version is captured into /wavesurfer/version so app/utils/version.py can
# report it without a rebuild changing what "current" means. The runtime stage
# copies both files to app/static/vendor/wavesurfer/, which is gitignored.
ARG WAVESURFER_VERSION=latest
ADD https://unpkg.com/wavesurfer.js@${WAVESURFER_VERSION}/package.json /tmp/wavesurfer-package.json
RUN set -euo pipefail; \
    resolved="$(python -c 'import json,sys; print(json.load(open("/tmp/wavesurfer-package.json"))["version"])')"; \
    [[ -n "${resolved}" ]] || { echo "could not resolve wavesurfer.js version" >&2; exit 1; }; \
    echo "Fetching wavesurfer.js ${resolved} (requested: ${WAVESURFER_VERSION})"; \
    mkdir -p /wavesurfer/dist/plugins; \
    base="https://unpkg.com/wavesurfer.js@${resolved}"; \
    curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 \
        --connect-timeout 5 --max-time 120 \
        -o /wavesurfer/dist/wavesurfer.esm.js "${base}/dist/wavesurfer.esm.js"; \
    curl --proto '=https' --tlsv1.2 -fsSL --retry 5 --retry-delay 2 \
        --connect-timeout 5 --max-time 120 \
        -o /wavesurfer/dist/plugins/regions.esm.js "${base}/dist/plugins/regions.esm.js"; \
    test -s /wavesurfer/dist/wavesurfer.esm.js; \
    test -s /wavesurfer/dist/plugins/regions.esm.js; \
    printf '%s\n' "${resolved}" > /wavesurfer/version; \
    rm -f /tmp/wavesurfer-package.json

FROM ${PYTHON_BASE} AS runtime

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# The one apt layer whose packages actually ship, so this is the stage the
# daily APT_CACHE_DATE value matters most to.
ARG APT_CACHE_DATE
ARG VCS_REF

COPY docker/apt-no-distro-media.pref /etc/apt/preferences.d/no-distro-media

RUN echo "APT cache: ${APT_CACHE_DATE}" && \
    apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ffmpeg /opt/ffmpeg/bin/ffmpeg /opt/ffmpeg/bin/ffprobe /usr/local/bin/

WORKDIR /app

COPY --from=builder /venv /venv

COPY --from=builder /usr/local/bin/deno /usr/local/bin/deno

ENV VIRTUAL_ENV=/venv \
    PATH="/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN --mount=type=bind,source=docker/essentia_check.py,target=/tmp/essentia_check.py \
    python -m pip check && \
    python -c "import numpy, torch, essentia, essentia.standard, yt_dlp" && \
    python /tmp/essentia_check.py && \
    echo "essentia $(python -c 'from importlib import metadata; print(metadata.version("essentia"))')" && \
    ffmpeg -version | head -n 1 && \
    ffprobe -version | head -n 1 && \
    echo "yt-dlp $(yt-dlp --version)" && \
    echo "yt-dlp-ejs $(python -c 'from importlib import metadata; print(metadata.version("yt-dlp-ejs"))')" && \
    deno --version | head -n 1 && \
    [[ "$(command -v ffmpeg)" == "/usr/local/bin/ffmpeg" ]]

# Audio-decode regression gate. Since TorchAudio 2.9 beat_this decodes via the
# optional TorchCodec backend and falls back to soundfile when it is absent;
# that fallback is the fix this gate guards. Rather than only importing the
# modules, it writes a tiny real WAV and actually runs
# beat_this.preprocessing.load_audio() on it, so a broken or missing decode path
# fails the build instead of passing a silent import. Any exception or failed
# assertion aborts the script, and the heredoc runs under `set -o pipefail`
# bash, so a non-zero exit fails `docker build`. The assertions mirror
# tests/test_bpm_beat_this.py::test_beat_this_load_audio_decodes_a_tiny_wav
# (16000 Hz, non-empty waveform) so the gate and the unit test agree.
RUN python <<'PYGATE'
import os

import numpy as np
import soundfile as sf
from beat_this.preprocessing import load_audio

wav_path = "/tmp/beat_this_gate.wav"
samplerate = 16000
# 0.1 s of mono audio; enough to prove the decoder reads a real file.
tone = np.sin(np.linspace(0, 2 * np.pi * 440, samplerate // 10)).astype(np.float32)

try:
    sf.write(wav_path, tone, samplerate)
    waveform, decoded_rate = load_audio(wav_path)
    assert decoded_rate == samplerate, f"unexpected sample rate: {decoded_rate}"
    assert len(waveform) > 0, "decoded waveform is empty"
finally:
    try:
        os.remove(wav_path)
    except FileNotFoundError:
        pass

print(f"beat_this decode gate: load_audio decoded {len(waveform)} frames at {decoded_rate} Hz")
PYGATE

RUN useradd -u 1000 -m --no-log-init appuser

# --chmod=a+rX is the old `RUN chmod -R a+rX ./app ./middleware` folded into
# the copy itself. A RUN after COPY that touches every file's mode duplicates
# both trees into a second layer - ~6 MB per architecture re-shipped on every
# push and pull for metadata alone. The symbolic form keeps the
# old semantics exactly: regular files stay non-executable, directories stay
# traversable, and appuser (the uid the container runs as) can read
# everything even when the local build context carried tighter umask modes.
#
# Symbolic --chmod needs Dockerfile frontend 1.14 or newer, which is why the
# syntax line at the top of this file follows the rolling `1` tag. Under the
# 1.7 frontend it used to name, the mode was accepted and then silently ignored
# for everything below the destination directory - verified against both
# frontends: 1.7 left a 700 subdirectory and a 600 file untouched, `1` applies
# 755/644 as intended. Requiring a current frontend is no new requirement
# anyway: this file already mandates BuildKit via TARGETARCH.
COPY --chmod=a+rX app ./app
COPY --chmod=a+rX middleware ./middleware
# Copy the freshly fetched WaveSurfer bundle to the served path
# (app/static/vendor/wavesurfer/dist/...), so trim.js imports the build-time
# @latest version.
COPY --from=builder --chmod=a+rX /wavesurfer/dist /app/app/static/vendor/wavesurfer/dist
RUN test -s ./app/static/img/fetchly_watermark.png && \
    test -s ./app/static/fonts/roboto-flex.ttf && \
    ffmpeg -hide_banner -v error \
        -f lavfi -i "color=c=black:s=16x16:d=0.04" \
        -vf "drawtext=fontfile=/app/app/static/fonts/roboto-flex.ttf:text=fetchly" \
        -frames:v 1 -f null -
# app/utils/version.py reads [project] version straight out of pyproject.toml,
# while BUILD_INFO is generated in the image so local builds leave no root file.
COPY --chmod=a+r pyproject.toml ./
RUN printf '%s\n' "${VCS_REF}" > /app/BUILD_INFO
COPY --chmod=a+r CHANGELOG.md ./
# The version of the WaveSurfer bundle the builder actually fetched, outside
# app/static/ so it is never served. entrypoint.sh reads it at container start
# and exports WAVESURFER_VERSION for app/utils/version.py to report, so the
# Settings -> System tile tracks the build-time @latest fetch rather than a
# stale committed pin.
COPY --from=builder --chmod=a+r /wavesurfer/version /app/.wavesurfer_version
COPY --chmod=755 docker/entrypoint.sh /entrypoint.sh

RUN bash -n /entrypoint.sh && \
    ! grep -q $'\r' /entrypoint.sh

RUN mkdir -p /app/data/jobs /app/data/cookies && \
    chown -R appuser:appuser /app/data

# Unprivileged from the first process on: the entrypoint changes no ownership.
USER appuser
ENV DATA_DIR=/app/data \
    HOST=0.0.0.0 \
    PORT=8000 \
    WORKERS=1 \
    TIMEOUT=60

EXPOSE 8000

# Declared last: version and build date change on every build, so keeping them
# below all expensive layers means they invalidate nothing but the label layer.
# APT_CACHE_DATE stays separate (daily date, shared across architectures).
ARG APP_VERSION=dev
ARG BUILD_DATE=unknown
LABEL org.opencontainers.image.title="fetchly" \
      org.opencontainers.image.description="Multi-platform video downloader with live dashboard, waveform trimming and BPM analysis" \
      org.opencontainers.image.source="https://github.com/Gill-Bates/fetchly" \
      org.opencontainers.image.licenses="MPL-2.0" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.created="${BUILD_DATE}"

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:' + os.environ.get('PORT','8000') + '/health', timeout=2)" || exit 1

ENTRYPOINT ["/entrypoint.sh"]
