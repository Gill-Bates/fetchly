#!/usr/bin/env bash
# Description: Start the local UI audit application and wait for a serving login endpoint.
# Author: Gill-Bates
# Help: https://github.com/Gill-Bates/fetchly/blob/main/.github/scripts/ui-start-application.sh

source .github/scripts/release-shell-common.sh
DEPENDENCIES=(python curl mkdir sleep nohup)

main() {
    require_tools "$@"
    local status attempt
    mkdir -p "${AUDIT_OUTPUT_DIR:?}" "${DATA_DIR:?}" || exit "$?"
    FETCHLY_SECRET_KEY="$(python -c 'import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())')" \
        || exit "$?"
    export FETCHLY_SECRET_KEY
    printf '::add-mask::%s\n' "$FETCHLY_SECRET_KEY"
    export SPEEDTEST_ENABLED=false HOST=127.0.0.1 PORT=8000 LOG_LEVEL=INFO TZ=UTC NO_COLOR=1
    nohup python run.py > "${SERVER_LOG:?}" 2>&1 &
    log info "server pid: $!"
    for ((attempt = 0; attempt < 60; attempt++)); do
        status="$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 http://127.0.0.1:8000/login || true)"
        # Both the login page and the unconfigured-auth redirect prove the application is serving.
        if [[ "$status" == 200 || "$status" == 303 ]]; then
            log info "application is up (HTTP ${status})"
            exit 0
        fi
        sleep 1
    done
    log error 'application did not become reachable within 60s'
    filter_output < "$SERVER_LOG"
    exit 1
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -uo pipefail
    main "$@"
fi
