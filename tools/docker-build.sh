#!/usr/bin/env bash
#
# tools/docker-build.sh
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

# Local image build: resolves the newest BtbN autobuild, the current essentia
# master and the newest stable FFTW 3.x once, then runs `docker build` with them.
# The private gillbates-* wheels are built first (docker/Dockerfile.wheels), verified against uv.lock
# and handed to the image build as the build context `wheels`. Extra arguments go to docker build.
# Usage: RELEASE_TOKEN=<token> tools/docker-build.sh -t fetchly:dev
set -euo pipefail

# Global, so the EXIT trap still sees it after main returns.
artifact=
DEPENDENCIES=(curl git python3 docker mktemp)

usage() {
	printf '%s\n' 'Usage: tools/docker-build.sh [docker build options]' \
		'Build verified private wheels and the runtime image; requires RELEASE_TOKEN.' \
		'Dependencies: curl git python3 docker mktemp.' \
		'Example: tools/docker-build.sh -t fetchly:local'
}

cleanup() {
	local status=$?
	if [[ -n "$artifact" ]]; then
		rm -rf -- "$artifact"
	fi
	return "$status"
}

main() {
	local root tag ref releases fftw fftw_version fftw_md5
	if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then
		usage
		return
	fi
	root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
	: "${RELEASE_TOKEN:?export RELEASE_TOKEN with read access to Gill-Bates/python-libraries}"
	local dep
	for dep in "${DEPENDENCIES[@]}"; do
		command -v "$dep" >/dev/null || { echo "missing dependency: $dep" >&2; return 1; }
	done

	# Without the ref a cached essentia layer would hide a newer upstream master.
	ref="$(git ls-remote https://github.com/MTG/essentia.git refs/heads/master | cut -f1)"
	[[ "$ref" =~ ^[0-9a-f]{40}$ ]] || { echo "cannot resolve essentia master" >&2; return 1; }

	fftw="$("${root}/docker/build-essentia.sh" resolve-fftw)" || return 1
	fftw_version="$(sed -n 's/^fftw_version=//p' <<<"$fftw")"
	fftw_md5="$(sed -n 's/^fftw_md5=//p' <<<"$fftw")"
	releases="$(curl --proto '=https' --tlsv1.2 -fsSL 'https://api.github.com/repos/BtbN/FFmpeg-Builds/releases?per_page=20')"
	tag="$(python3 -c '
import json, sys
for r in json.load(sys.stdin):
    if not r.get("draft") and r["tag_name"].startswith("autobuild-"):
        print(r["tag_name"])
        break
' <<<"$releases")"
	[[ "$tag" =~ ^autobuild-[0-9-]+$ ]] || { echo "cannot resolve a BtbN autobuild tag" >&2; return 1; }

	cd "$root"
	trap cleanup EXIT
	trap 'exit 130' INT
	trap 'exit 143' TERM
	artifact="$(mktemp -d)"
	DOCKER_BUILDKIT=1 docker build -f docker/Dockerfile.wheels --target export \
		--secret id=python_libraries_token,env=RELEASE_TOKEN \
		--output "type=local,dest=${artifact}" .
	python3 tools/private_wheels.py --lock uv.lock verify "$artifact" >/dev/null
	DOCKER_BUILDKIT=1 docker build -f docker/Dockerfile --target runtime \
		--build-context "wheels=${artifact}/wheels" \
		--build-arg "ESSENTIA_REF=${ref}" \
		--build-arg "FFTW_VERSION=${fftw_version}" \
		--build-arg "FFTW_MD5=${fftw_md5}" \
		--build-arg "FFMPEG_RELEASE_URL=https://github.com/BtbN/FFmpeg-Builds/releases/download/${tag}" \
		"$@" .
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
	main "$@"
fi
