# syntax=docker/dockerfile:1

ARG PYTHON_BASE=python:3.14-slim@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f
ARG VCS_REF=dev
# APT cache invalidation: pass --build-arg APT_CACHE_DATE="$(date -u +%Y-%m-%d)"
# to refresh apt packages daily (prevents using stale cached layers).
#
# A global ARG is only visible to the stages that redeclare it, so every stage
# that references it below carries its own `ARG APT_CACHE_DATE` - without that
# line the value passed on the command line reaches nothing.
ARG APT_CACHE_DATE=""

# Upstream librespeed-cli (LGPL-3.0, licence shipped beside it); the Debian package predates --json-stream.
FROM ${PYTHON_BASE} AS librespeed
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
ARG LIBRESPEED_CLI_VERSION=1.0.15
ARG LIBRESPEED_CLI_SHA256_AMD64=78c94e6e9cdd69bc4c3fb393ef12a132363a0e9b3f725c5cfd193de5b66e11de
ARG LIBRESPEED_CLI_SHA256_ARM64=ebba182d9bc9cda28f2e1c3be829d71acd2440d4794b7aa7998ce4e40e8a2f0f
ARG TARGETARCH
RUN case "$TARGETARCH" in \
        amd64) sha256="$LIBRESPEED_CLI_SHA256_AMD64" ;; \
        arm64) sha256="$LIBRESPEED_CLI_SHA256_ARM64" ;; \
        *) echo "unsupported TARGETARCH: $TARGETARCH" >&2; exit 1 ;; \
    esac; \
    url="https://github.com/librespeed/speedtest-cli/releases/download/v${LIBRESPEED_CLI_VERSION}/librespeed-cli_${LIBRESPEED_CLI_VERSION}_linux_${TARGETARCH}.tar.gz"; \
    python -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], "/tmp/cli.tar.gz")' "$url"; \
    echo "$sha256  /tmp/cli.tar.gz" | sha256sum -c -; \
    mkdir -p /out; \
    tar -xzf /tmp/cli.tar.gz -C /out librespeed-cli LICENSE; \
    python -c 'import hashlib,json,pathlib,re,subprocess,sys; binary=pathlib.Path("/out/librespeed-cli"); actual=subprocess.run([str(binary),"--version"],check=True,capture_output=True,text=True,timeout=30).stdout; match=re.search(r"^librespeed-cli v([0-9]+\.[0-9]+\.[0-9]+) ",actual); match and match[1]==sys.argv[1] or sys.exit("librespeed release identity mismatch"); record={"name":"librespeed-cli","version":match[1],"architecture":sys.argv[2],"source_url":sys.argv[3],"archive_sha256":sys.argv[4],"path":"/usr/local/bin/librespeed-cli","sha256":hashlib.sha256(binary.read_bytes()).hexdigest()}; pathlib.Path("/out/component.json").write_text(json.dumps(record)+"\n")' "$LIBRESPEED_CLI_VERSION" "$TARGETARCH" "$url" "$sha256"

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
# No default: pass a dated autobuild-* release. Its assets are immutable, so both architectures of a
# release extract the same ffmpeg build.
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

# The private gillbates-* wheels are built and checked once per run and architecture by
# docker/Dockerfile.wheels; CI and `tools/docker-build.sh` supply them as the named build
# context `wheels`. This empty default only keeps the stage resolvable for `docker build --check`.
FROM scratch AS wheels

# uv only exports the locked public requirements here; it never reaches the runtime stage. essentia (built
# locally) and the gillbates-* wheels are not exported; torch and torchaudio are split off because only the
# CPU index serves their +cpu builds.
FROM ${UV_IMAGE} AS uv
FROM ${PYTHON_BASE} AS requirements
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
COPY --from=uv /uv /usr/local/bin/uv
RUN --mount=type=bind,source=pyproject.toml,target=/src/pyproject.toml \
    --mount=type=bind,source=uv.lock,target=/src/uv.lock \
    set -euo pipefail; \
    cd /src; \
    uv export --frozen --no-dev --no-emit-project --no-annotate --no-header > /tmp/full.txt; \
    mkdir /requirements; \
    awk -v pub=/requirements/public.txt -v torch=/requirements/torch.txt \
        '/^[^ \t]/ { name = tolower($0); sub(/[ =@;].*/, "", name); \
            out = (name == "essentia" || name ~ /^gillbates-/) ? "/dev/null" : (name == "torch" || name == "torchaudio") ? torch : pub } \
         { print > out }' /tmp/full.txt; \
    test -s /requirements/public.txt; \
    [[ "$(grep -c '^torch\(audio\)\?==.*+cpu' /requirements/torch.txt)" == 2 ]]; \
    ! grep -qiE '^(essentia|gillbates-|torch)' /requirements/public.txt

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

COPY --from=essentia /wheels /tmp/essentia-wheels

# torch and torchaudio are locked as +cpu builds that only the PyTorch CPU index serves, because from PyPI
# both resolve to the CUDA build. pip has no index priority, so that index is used for these two
# requirements alone (the hashes of uv.lock decide), and PyPI serves everything else.
ENV TORCH_CPU_INDEX=https://download.pytorch.org/whl/cpu \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Public dependencies install from the hashed export of uv.lock, wheels only. essentia is the locally built wheel of
# the essentia stage (one ESSENTIA_REF per release); a missing wheel is a hard error, never a PyPI fallback. Its
# runtime dependencies numpy, pyyaml and six are locked. The gillbates-* wheels are the ones CI tested, checked against
# uv.lock; pip compiles bytecode for their stubs, which is removed because the allowlist and cache scan treat it as a leak.
RUN --mount=type=bind,from=wheels,target=/tmp/libs-wheels \
    --mount=type=bind,from=requirements,source=/requirements,target=/tmp/requirements \
    --mount=type=bind,source=tools/private_wheels.py,target=/tmp/private_wheels.py \
    --mount=type=bind,source=uv.lock,target=/tmp/uv.lock \
    --mount=type=bind,source=pyproject.toml,target=/tmp/pyproject.toml \
    set -euo pipefail; \
    python -m venv "$VIRTUAL_ENV"; \
    shopt -s nullglob; \
    essentia_wheels=(/tmp/essentia-wheels/essentia-*.whl); \
    (( ${#essentia_wheels[@]} > 0 )) || \
        { echo "no essentia wheel came from the essentia stage - it must build on every architecture" >&2; exit 1; }; \
    [[ -s /tmp/essentia-wheels/essentia.commit ]] || \
        { echo "essentia stage did not record the built commit" >&2; exit 1; }; \
    cp /tmp/essentia-wheels/essentia.commit "$VIRTUAL_ENV/.essentia-commit"; \
    pip install --no-cache-dir --require-hashes --only-binary :all: --no-deps -r /tmp/requirements/public.txt; \
    pip install --no-cache-dir --require-hashes --only-binary :all: --no-deps \
        --index-url "$TORCH_CPU_INDEX" -r /tmp/requirements/torch.txt; \
    echo "Installing locally built essentia: ${essentia_wheels[*]}"; \
    pip install --no-cache-dir --no-deps "${essentia_wheels[@]}"; \
    python /tmp/private_wheels.py --lock /tmp/uv.lock wheels /tmp/libs-wheels > /tmp/wheel-paths; \
    python -c 'import pathlib,tomllib; names={r.split(" @ ",1)[0].replace("-","_") for r in tomllib.loads(pathlib.Path("/tmp/pyproject.toml").read_text())["project"]["dependencies"] if r.startswith("gillbates-")}; p=pathlib.Path("/tmp/wheel-paths"); paths=p.read_text().splitlines(); p.write_text("".join(w+"\n" for w in paths if pathlib.Path(w).name.split("-",1)[0] in names))'; \
    mapfile -t libs_wheels < /tmp/wheel-paths; \
    (( ${#libs_wheels[@]} > 0 )) || \
        { echo "no gillbates wheel in the wheels build context" >&2; exit 1; }; \
    pip install --no-cache-dir --no-deps "${libs_wheels[@]}"; \
    pip check; \
    ! pip list --format=freeze | grep -iE '^(nvidia|triton|cuda)' || \
        { echo "a CUDA package was installed" >&2; exit 1; }; \
    find "$VIRTUAL_ENV" -type d -name __pycache__ -path '*/gillbates_*' -prune -exec rm -rf {} +; \
    python -c 'import importlib, pathlib, sys; [importlib.import_module(pathlib.Path(w).name.split("-", 1)[0]) for w in sys.argv[1:]]' "${libs_wheels[@]}"; \
    rm -rf /tmp/essentia-wheels /tmp/wheel-paths; \
    python -c "from gillbates_lalal_ai import LalalClient, LalalError, LalalUnavailableError, StemType, parse_minutes_left; LalalClient('build-test', max_download_bytes=lambda: 1024); assert parse_minutes_left({'minutes_left': 1.5}) == 1.5 and parse_minutes_left({'minutes_left': 0}) == 0.0; assert StemType.VOCALS.value == 'vocals'; assert issubclass(LalalUnavailableError, LalalError)"; \
    python -c 'import torch; assert torch.version.cuda is None and torch.__version__.endswith("+cpu"), torch.__version__; print("torch", torch.__version__, "(cpu)")'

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
# "Fetching WaveSurfer" in docker/AGENTS.md).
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
    python -c 'import hashlib,json,pathlib,re; p=json.loads(pathlib.Path("/tmp/wavesurfer-package.json").read_text()); v=p["version"]; n=p["name"]; n == "wavesurfer.js" and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) or exit("invalid WaveSurfer identity"); files=["wavesurfer.esm.js","plugins/regions.esm.js"]; record={"name":n,"version":v,"source_url":"https://unpkg.com/wavesurfer.js@"+v,"files":[{"path":f,"sha256":hashlib.sha256((pathlib.Path("/wavesurfer/dist")/f).read_bytes()).hexdigest()} for f in files]}; pathlib.Path("/wavesurfer/component.json").write_text(json.dumps(record)+"\n")'; \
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

# gillbates-speedtest only runs the binary from this trusted location.
COPY --from=librespeed --chmod=0755 /out/librespeed-cli /usr/local/bin/librespeed-cli
COPY --from=librespeed --chmod=0444 /out/LICENSE /usr/share/doc/librespeed-cli/LICENSE
COPY --from=librespeed --chmod=0444 /out/component.json /usr/share/fetchly/components/librespeed.json
RUN librespeed-cli --version

WORKDIR /app

COPY --from=builder /venv /venv

COPY --from=builder /usr/local/bin/deno /usr/local/bin/deno

ENV VIRTUAL_ENV=/venv \
    PATH="/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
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
COPY --from=builder --chmod=0444 /wavesurfer/component.json /usr/share/fetchly/components/wavesurfer.json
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
