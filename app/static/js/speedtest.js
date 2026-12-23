//
// app/static/js/speedtest.js
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
//

import { showToast } from "./toast.js";
import { getCsrfToken } from "./utils.js";

const PHASE_LABELS = Object.freeze({
    ping: "Measuring latency…",
    download: "Measuring download…",
    upload: "Measuring upload…",
});
const COUNTRY_CODE_RE = /^[a-z]{2}$/;
const RECONNECT_DELAY_MS = 3000;

/** @returns {string} city and network of the server, or an empty string */
export function formatServerNetwork(result) {
    const network = [result.server_asn ? `AS${result.server_asn}` : "", result.server_as_org || ""]
        .filter(Boolean)
        .join(" ");
    return [result.server_city || "", network].filter(Boolean).join(" · ");
}

/** @returns {{phase: string, percent: string, rate: string}} texts of a running measurement */
export function describeProgress(progress) {
    if (!progress) {
        return { phase: "Initializing…", percent: "0%", rate: "" };
    }
    const measuring = progress.phase === "download" || progress.phase === "upload";
    return {
        phase: PHASE_LABELS[progress.phase] || progress.message || "Running…",
        percent: `${Math.max(0, Math.min(100, Math.round(progress.progress * 100)))}%`,
        rate: measuring && Number.isFinite(progress.mbps) ? `${progress.mbps.toFixed(2)} Mbit/s` : "",
    };
}

function renderResult(card, result) {
    const set = (name, text) => {
        card.querySelector(`[data-speedtest-${name}]`).textContent = text;
    };
    card.querySelector("[data-speedtest-result]").classList.toggle("d-none", !result);
    card.querySelector("[data-speedtest-empty]").classList.toggle("d-none", Boolean(result));
    if (!result) return;

    set("download", `${result.download_mbit} Mbit/s`);
    set("upload", `${result.upload_mbit} Mbit/s`);
    set("rtt", `${result.rtt_ms} ms (±${result.jitter_ms})`);
    set("server", result.server || "unknown");
    set("network", formatServerNetwork(result));
    set("tls", result.tls_version || "–");
    set("date", new Date(result.measured_at).toLocaleString());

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

    const close = () => {
        window.clearTimeout(reconnectTimer);
        stream?.close();
        stream = null;
    };
    const open = () => {
        close();
        stream = new EventSource("/api/speedtest/events");
        stream.onmessage = (event) => {
            const state = JSON.parse(event.data);
            if (state.type === "resync_required") {
                open();
                return;
            }
            if (state.type !== "speedtest") {
                close();
                return;
            }
            renderSpeedtest(card, state);
            button.disabled = !allowed || state.running;
            if (wasRunning && !state.running && !state.error) {
                showToast("Speed test completed", "success");
            }
            wasRunning = state.running;
        };
        stream.onerror = () => {
            if (stream?.readyState !== EventSource.CLOSED) return;
            reconnectTimer = window.setTimeout(open, RECONNECT_DELAY_MS);
        };
    };

    button.addEventListener("click", async () => {
        button.disabled = true;
        try {
            const response = await fetch("/api/speedtest/run", {
                method: "POST",
                credentials: "same-origin",
                headers: { "X-CSRF-Token": getCsrfToken() },
            });
            if (response.ok) return;
            const payload = await response.json().catch(() => ({}));
            showToast(payload.detail || "Could not start the speed test", "error");
        } catch {
            showToast("Could not start the speed test", "error");
        }
        button.disabled = false;
    });

    tab.addEventListener("shown.bs.tab", open);
    tab.addEventListener("hidden.bs.tab", close);
    window.addEventListener("pagehide", close);
    if (panel.classList.contains("active")) open();
}
