//
// app/static/js/job.js
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import { CONFIG, DOWNLOADABLE_STATUSES, TERMINAL_STATUSES } from "./config.js";
import { getStatusPillClass, getStatusText, toProgressPercent } from "./ui.js";
import { fetchJob } from "./api.js";
import { formatNumber, localizeValues } from "./utils.js";

const script = document.getElementById("jobStatusScript");
const jobId = script?.dataset.jobId;
const initialStatus = script?.dataset.initialStatus || "";

if (!jobId) {
    throw new Error("Missing job status script configuration");
}

const statusEl = document.getElementById("status");
const messageEl = document.getElementById("message");
const bpmEl = document.getElementById("bpmValue");
const bpmRowEl = document.getElementById("bpmRow");
const confidenceEl = document.getElementById("bpmConfidence");
const linkEl = document.getElementById("downloadLink");

localizeValues(document);
const progressBar = document.getElementById("progressBar");
const progressRow = document.getElementById("progressRow");
const progressLabel = document.getElementById("progressLabel");
const etaText = document.getElementById("etaText");
const statusText = document.getElementById("statusText");

let shouldReconnect = !TERMINAL_STATUSES.has(initialStatus);
let stream = null;
// Bumped for every live payload applied; a snapshot requested earlier is stale.
let liveRevision = 0;
let terminalShown = TERMINAL_STATUSES.has(initialStatus);
let pageActive = true;
let reconnectTimer = null;
let recoveringStream = null;

function clearReconnectTimer() {
    window.clearTimeout(reconnectTimer);
    reconnectTimer = null;
}

function updateStatus(payload) {
    statusText.textContent = getStatusText(payload.status, payload.progress);
    statusEl.className = getStatusPillClass(payload.status);
}

function updateProgress(payload) {
    // Re-derived from every payload, so a phase change with no progress/eta
    // clears the previous phase's bar and ETA.
    const pct = toProgressPercent(payload.progress);
    const hasProgress = pct !== null;
    progressRow.classList.toggle("d-none", !hasProgress);
    progressLabel.classList.toggle("d-none", !hasProgress);
    if (hasProgress) {
        progressBar.style.width = `${pct}%`;
        progressBar.setAttribute("aria-valuenow", String(pct));
    } else {
        progressBar.style.width = "0%";
        progressBar.setAttribute("aria-valuenow", "0");
    }

    if (payload.eta_seconds != null) {
        const seconds = Math.max(0, Math.round(Number(payload.eta_seconds) || 0));
        etaText.textContent = seconds > 60
            ? `~${Math.round(seconds / 60)} min remaining`
            : `~${seconds}s remaining`;
    } else {
        etaText.textContent = "";
    }
}

function applyPayload(payload) {
    if (!payload || String(payload.id) !== jobId) {
        return;
    }

    updateStatus(payload);
    messageEl.textContent = payload.message || "–";

    if (payload.bpm != null) {
        bpmEl.textContent = String(payload.bpm);
        bpmRowEl.classList.remove("text-muted");
    }

    if (payload.bpm_confidence != null) {
        confidenceEl.textContent = formatNumber(payload.bpm_confidence, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }

    updateProgress(payload);

    // Downloadable != terminal ("analysis" is downloadable), so toggle the
    // link on every status update.
    if (payload.status) {
        linkEl.classList.toggle("d-none", !DOWNLOADABLE_STATUSES.has(payload.status));
    }

    if (payload.status && TERMINAL_STATUSES.has(payload.status)) {
        terminalShown = true;
        shouldReconnect = false;
        clearReconnectTimer();
        stream?.close();
    }
}

async function reconcileJob(owner = stream) {
    const revision = liveRevision;
    // no-store: never reuse a response (or in-flight request) older than this call.
    const payload = await fetchJob(jobId, { cache: "no-store" });
    // A live update (or a terminal state shown from one) is newer than this snapshot.
    if (!pageActive || owner !== stream || revision !== liveRevision || terminalShown) {
        return;
    }
    applyPayload(payload);
}

function handleMessage(event) {
    let payload;
    try {
        payload = JSON.parse(event.data);
    } catch {
        return;
    }
    if (!payload || typeof payload !== "object") {
        return;
    }
    if (payload.type === "authentication_required") {
        // Session gone server-side: stop reconnecting and close before
        // navigating so a late event cannot reopen the stream.
        shouldReconnect = false;
        clearReconnectTimer();
        stream?.close();
        window.location.replace("/login");
        return;
    }

    if (payload.type === "resync_required") {
        if (payload.job_id && String(payload.job_id) !== jobId) {
            return;
        }
        void reconcileJob().catch(() => {
            // The normal EventSource reconnect/error path will retry recovery.
        });
        return;
    }

    if (String(payload.id) !== jobId) {
        return;
    }

    liveRevision += 1;
    applyPayload(payload);
}

// A non-200 answer closes the EventSource for good, so the browser never retries it.
async function recoverClosedStream(owner) {
    if (recoveringStream === owner) return;
    recoveringStream = owner;
    try {
        await reconcileJob(owner);
    } catch (error) {
        if (!pageActive || owner !== stream || !shouldReconnect) return;
        if (error?.status === 401 || error?.status === 403) {
            shouldReconnect = false;
            window.location.replace("/login");
            return;
        }
        if (error?.status === 404) {
            shouldReconnect = false;
            return;
        }
    } finally {
        if (recoveringStream === owner) recoveringStream = null;
    }
    if (!pageActive || owner !== stream || !shouldReconnect) return;
    clearReconnectTimer();
    reconnectTimer = window.setTimeout(() => {
        reconnectTimer = null;
        connect();
    }, CONFIG.SSE_RECONNECT_MS);
}

function connect() {
    if (!pageActive || !shouldReconnect || (stream && stream.readyState !== EventSource.CLOSED)) {
        return;
    }

    clearReconnectTimer();
    const owner = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`, { withCredentials: true });
    stream = owner;
    owner.onopen = () => {
        if (!pageActive || owner !== stream) return;
        void reconcileJob(owner).catch(() => {
            // The SSE stream remains the primary update path.
        });
    };
    owner.onmessage = (event) => {
        if (pageActive && owner === stream) handleMessage(event);
    };
    owner.onerror = () => {
        if (!pageActive || owner !== stream || !shouldReconnect) {
            return;
        }

        const reconnectSuffix = " · RECONNECTING";
        if (!statusText.textContent.endsWith(reconnectSuffix)) {
            statusText.textContent = `${statusText.textContent}${reconnectSuffix}`;
        }
        if (owner.readyState === EventSource.CLOSED) {
            void recoverClosedStream(owner);
        }
    };
}

if (shouldReconnect) {
    connect();
}

window.addEventListener("pagehide", () => {
    pageActive = false;
    clearReconnectTimer();
    stream?.close();
});
window.addEventListener("pageshow", (event) => {
    pageActive = true;
    if (event.persisted && shouldReconnect) {
        connect();
    }
});
