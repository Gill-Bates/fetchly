//
// app/static/js/speedtest.js
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import { apiCall, fetchStats } from "./api.js";
import { CONFIG } from "./config.js";
import { showToast } from "./toast.js";
import { EMPTY_VALUE, formatDateTime, formatNumber, getCsrfToken } from "./utils.js";

const PHASE_LABELS = Object.freeze({
    ping: "Measuring latency…",
    download: "Measuring download…",
    upload: "Measuring upload…",
});
const COUNTRY_CODE_RE = /^[a-z]{2}$/;

/** @returns {string} city and network of the server, or an empty string */
export function formatServerNetwork(result) {
    const network = [result.server_asn ? `AS${result.server_asn}` : "", result.server_as_org || ""]
        .filter(Boolean)
        .join(" ");
    return [result.server_city || "", network].filter(Boolean).join(" · ");
}

/**
 * Texts of a running measurement.
 * @param {object | null} progress
 * @param {string | string[] | undefined} [locale] defaults to the browser locale
 * @returns {{phase: string, percent: string, rate: string}}
 */
export function describeProgress(progress, locale = undefined) {
    if (!progress) {
        return { phase: "Initializing…", percent: "0%", rate: "" };
    }
    const measuring = progress.phase === "download" || progress.phase === "upload";
    return {
        phase: PHASE_LABELS[progress.phase] || progress.message || "Running…",
        percent: `${Number.isFinite(progress.progress) ? Math.max(0, Math.min(100, Math.round(progress.progress * 100))) : 0}%`,
        rate: measuring && Number.isFinite(progress.mbps) ? `${formatNumber(progress.mbps, { locale, minimumFractionDigits: 2, maximumFractionDigits: 2 })} Mbit/s`
            : "",
    };
}

function renderResult(card, result) {
    const set = (name, text) => {
        card.querySelector(`[data-speedtest-${name}]`).textContent = text;
    };
    card.querySelector("[data-speedtest-result]").classList.toggle("d-none", !result);
    card.querySelector("[data-speedtest-empty]").classList.toggle("d-none", Boolean(result));
    if (!result) return;

    const wholeNumber = { maximumFractionDigits: 0 };
    set("download", `${formatNumber(result.download_mbit, wholeNumber)} Mbit/s`);
    set("upload", `${formatNumber(result.upload_mbit, wholeNumber)} Mbit/s`);
    set("rtt", `${formatNumber(result.rtt_ms, wholeNumber)} ms`);
    set("server", result.server || "unknown");
    set("network", formatServerNetwork(result));
    set("tls", result.tls_version || EMPTY_VALUE);
    set("date", formatDateTime(result.measured_at));

    const flag = card.querySelector("[data-speedtest-flag]");
    const code = String(result.country_code || "").toLowerCase();
    const known = COUNTRY_CODE_RE.test(code);
    flag.classList.toggle("d-none", !known);
    if (known) {
        flag.src = `/flags/${code}.svg`;
        flag.alt = `${code.toUpperCase()} flag`;
    }
}

export function renderSpeedtest(card, state) {
    const running = card.querySelector("[data-speedtest-running]");
    running.classList.toggle("d-none", !state.running);
    if (state.running) {
        const { phase, percent, rate } = describeProgress(state.progress);
        card.querySelector("[data-speedtest-phase]").textContent = phase;
        card.querySelector("[data-speedtest-percent]").textContent = percent;
        const rateNode = card.querySelector("[data-speedtest-rate]");
        rateNode.textContent = rate;
        rateNode.classList.toggle("d-none", !rate);
    }

    const error = card.querySelector("[data-speedtest-error]");
    error.textContent = state.error ? `Speed test failed: ${state.error}` : "";
    error.classList.toggle("d-none", !state.error);
    renderResult(card, state.result);
}

export function bindSpeedtest() {
    const card = document.querySelector("[data-speedtest]");
    const panel = document.getElementById("settingsSystemPanel");
    const tab = document.getElementById("settingsSystemTab");
    if (!card || !panel || !tab) return;

    const button = card.querySelector("[data-speedtest-run]");
    const allowed = !button.disabled;
    let stream = null;
    let reconnectTimer = null;
    let wasRunning = false;
    let lastMeasuredAt = null;

    const close = () => {
        window.clearTimeout(reconnectTimer);
        stream?.close();
        stream = null;
    };
    const reconnectLater = () => {
        close();
        reconnectTimer = window.setTimeout(open, CONFIG.SSE_RECONNECT_MS);
    };
    const leaveToLogin = () => {
        close();
        window.location.replace("/login");
    };
    // EventSource hides the HTTP status, so a refused stream needs a request that shows an expired login.
    const recoverClosedStream = async (closedStream) => {
        let status = null;
        try {
            await fetchStats({ cache: "no-store" });
        } catch (error) {
            status = error?.status;
        }
        if (stream !== closedStream) return;
        if (status === 401 || status === 403) leaveToLogin();
        else reconnectLater();
    };
    function open() {
        close();
        stream = new EventSource("/api/speedtest/events");
        stream.onmessage = (event) => {
            let state;
            try {
                state = JSON.parse(event.data);
            } catch {
                return;
            }
            if (!state || typeof state !== "object") return;
            if (state.type === "resync_required") {
                open();
                return;
            }
            if (state.type === "authentication_required") {
                leaveToLogin();
                return;
            }
            if (state.type === "shutdown") {
                reconnectLater();
                return;
            }
            if (state.type !== "speedtest") return;
            renderSpeedtest(card, state);
            button.disabled = !allowed || state.running;
            const measuredAt = state.result?.measured_at;
            if (wasRunning && !state.running && !state.error && measuredAt && measuredAt !== lastMeasuredAt) {
                showToast("Speed test completed", "success");
            }
            wasRunning = state.running;
            lastMeasuredAt = measuredAt || null;
        };
        stream.onerror = () => {
            if (stream?.readyState !== EventSource.CLOSED) return;
            void recoverClosedStream(stream);
        };
    }

    button.addEventListener("click", async () => {
        button.disabled = true;
        try {
            await apiCall("/api/speedtest/run", {
                method: "POST",
                credentials: "same-origin",
                headers: { "X-CSRF-Token": getCsrfToken() },
            });
            return;
        } catch (error) {
            showToast(error?.message || "Could not start the speed test", "error");
        }
        button.disabled = wasRunning;
    });

    tab.addEventListener("shown.bs.tab", open);
    tab.addEventListener("hidden.bs.tab", close);
    window.addEventListener("pagehide", close);
    window.addEventListener("pageshow", (event) => {
        if (event.persisted && panel.classList.contains("active")) open();
    });
    if (panel.classList.contains("active")) open();
}
