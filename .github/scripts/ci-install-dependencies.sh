#!/usr/bin/env bash
# Description: Install locked public dependencies and verified private wheels for CI or UI audit.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/ci-install-dependencies.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(uv python pip grep)

main() {
    require_tools "$@"
    local requirements
    local -a audio private_wheels extra=()
    case "${INSTALL_PROFILE:?}" in
        ci) requirements="$RUNNER_TEMP/requirements-ci.txt"; extra=(--extra dev) ;;
        web) requirements="$RUNNER_TEMP/requirements-audit.txt" ;;
        *) log error 'INSTALL_PROFILE must be ci or web'; exit 1 ;;
    esac
    mapfile -t audio < .github/audio-packages.txt || exit "$?"
    uv export --frozen "${extra[@]}" --no-emit-project --no-annotate --no-header \
        "${audio[@]/#/--no-emit-package=}" \
        | { grep -v '^gillbates-' || [[ $? == 1 ]]; } > "$requirements" || exit "$?"
    python .github/scripts/private_wheel_consumer.py --lock uv.lock verify "${ARTIFACT_DIR:?}" \
        > "$RUNNER_TEMP/private-wheels.txt" || exit "$?"
    mapfile -t private_wheels < "$RUNNER_TEMP/private-wheels.txt" || exit "$?"
    pip install --require-hashes --only-binary :all: --no-deps -r "$requirements" 2>&1 | filter_output || exit "$?"
    pip install --no-deps "${private_wheels[@]}" 2>&1 | filter_output || exit "$?"
    pip check 2>&1 | filter_output || exit "$?"
    if [[ "$INSTALL_PROFILE" == ci ]]; then
        python -c 'import importlib, pathlib, sys; [importlib.import_module(w.name.split("-")[0]) for w in pathlib.Path(sys.argv[1]).glob("gillbates_*.whl")]' \
            "$ARTIFACT_DIR/wheels" 2>&1 | filter_output || exit "$?"
    fi
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
