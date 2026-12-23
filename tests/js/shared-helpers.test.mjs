//
// tests/js/shared-helpers.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import test from "node:test";

globalThis.document = {
    cookie: "",
    documentElement: {
        dataset: {
            // api.js pulls in config.js, which refuses to load without these.
            lalalMaxDurationSeconds: "600",
            statusContract: "{\"downloadable\":[\"analysis\",\"analysis_done\",\"done\"],\"cancellable\":[\"downloading\",\"processing\",\"queued\",\"transcoding\"],\"retryable\":[\"cancelled\",\"error\"],\"terminal\":[\"analysis_done\",\"cancelled\",\"done\",\"error\"],\"progress\":[\"downloading\",\"transcoding\"],\"meta\":{\"analysis\":{\"label\":\"Analyzing\",\"color\":\"primary\"},\"analysis_done\":{\"label\":\"Done\",\"color\":\"success\"},\"cancelled\":{\"label\":\"Cancelled\",\"color\":\"secondary\"},\"done\":{\"label\":\"Done\",\"color\":\"success\"},\"downloading\":{\"label\":\"Downloading\",\"color\":\"primary\"},\"error\":{\"label\":\"Error\",\"color\":\"danger\"},\"processing\":{\"label\":\"Preparing\",\"color\":\"primary\"},\"queued\":{\"label\":\"Queued\",\"color\":\"primary\"},\"transcoding\":{\"label\":\"Transcoding\",\"color\":\"primary\"}}}",
        },
    },
    querySelector() {
        return null;
    },
};

const { toErrorMessage } = await import("../../app/static/js/api.js");
const { createLatestGuard, isSameTrimSelection, releaseLalalRun, resetLalalLabel, parseUtcTimestamp, splitSize, statParts } = await import("../../app/static/js/utils.js");

test("toErrorMessage reads every error shape the backend produces", () => {
    assert.equal(toErrorMessage({ detail: "Bad input" }), "Bad input");
    assert.equal(toErrorMessage({ detail: [{ msg: "field required" }, { msg: "too short" }] }), "field required; too short");
    assert.equal(toErrorMessage({ error: "Trim failed" }), "Trim failed");
    // trim.py wraps its message in a dict, which must not render as [object Object].
    assert.equal(toErrorMessage({ detail: { error: "Invalid trim_id format" } }), "Invalid trim_id format");
    assert.equal(toErrorMessage({}), "");
    assert.equal(toErrorMessage(null), "");
});

test("parseUtcTimestamp reads SQLite timestamps as UTC and passes ISO strings through", () => {
    assert.equal(parseUtcTimestamp("2026-01-02 03:04:05").toISOString(), "2026-01-02T03:04:05.000Z");
    assert.equal(parseUtcTimestamp("2026-01-02T03:04:05+02:00").toISOString(), "2026-01-02T01:04:05.000Z");
    assert.ok(Number.isNaN(parseUtcTimestamp("").getTime()));
    assert.ok(Number.isNaN(parseUtcTimestamp(null).getTime()));
});

test("splitSize separates the number from its unit", () => {
    assert.deepEqual(splitSize(1536, "en-US"), { value: "1.5", unit: "KiB" });
    assert.deepEqual(splitSize(0, "en-US"), { value: "0", unit: "B" });
});

test("statParts formats each dashboard tile", () => {
    assert.deepEqual(statParts("total_jobs", 12.9, "en-US"), { value: "12", unit: "" });
    assert.deepEqual(statParts("total_jobs", -3, "en-US"), { value: "0", unit: "" });
    assert.deepEqual(statParts("total_minutes", 3.14159, "en-US"), { value: "3.1", unit: "" });
    assert.deepEqual(statParts("total_lalal_minutes", "x", "en-US"), { value: "0", unit: "" });
    assert.deepEqual(statParts("total_bytes", 1536, "en-US"), splitSize(1536, "en-US"));
    assert.deepEqual(statParts("unknown", undefined, "en-US"), { value: "0", unit: "" });
});

test("isSameTrimSelection ties a pending result to the selection it was started for", () => {
    const frozen = { session: 3, revision: 7, trimId: "5000_30000" };
    assert.equal(isSameTrimSelection(frozen, { ...frozen }), true);
    // The user picked another range: revision moves and the trim id is discarded.
    assert.equal(isSameTrimSelection(frozen, { session: 3, revision: 8, trimId: null }), false);
    // Same revision, but the trim was re-materialised under another id.
    assert.equal(isSameTrimSelection(frozen, { ...frozen, trimId: "1000_2000" }), false);
    // The modal was closed and reopened.
    assert.equal(isSameTrimSelection(frozen, { ...frozen, session: 4 }), false);
});

const lalalButton = (text, dataset = {}) => ({ textContent: text, dataset: { lalalLabel: "Vocals", ...dataset } });

test("resetLalalLabel clears a finished label but keeps run progress", () => {
    const done = lalalButton("✓ Done", { lalalDone: "1" });
    assert.equal(resetLalalLabel(done), true);
    assert.equal(done.textContent, "Vocals");
    assert.equal(done.dataset.lalalDone, undefined);

    const running = lalalButton("Splitting 40%");
    assert.equal(resetLalalLabel(running), false);
    assert.equal(running.textContent, "Splitting 40%");

    // A reopened modal also drops stale progress text.
    assert.equal(resetLalalLabel(running, { force: true }), true);
    assert.equal(running.textContent, "Vocals");
});

test("resetLalalLabel leaves a never-used button alone", () => {
    const fresh = { textContent: "Vocals", dataset: {} };
    assert.equal(resetLalalLabel(fresh, { force: true }), false);
    assert.equal(fresh.textContent, "Vocals");
    assert.equal(resetLalalLabel(null), false);
});

test("releaseLalalRun only releases a run that still owns the stem", () => {
    const runs = new Map([["vocals", 2]]);
    assert.equal(releaseLalalRun(runs, "vocals", 1), false);
    assert.equal(runs.get("vocals"), 2);
    assert.equal(releaseLalalRun(runs, "vocals", 2), true);
    assert.equal(runs.has("vocals"), false);
});

test("describeAuthWarning flags login-required answers and ignores the rest", async () => {
    const { describeAuthWarning } = await import("../../app/static/js/utils.js");
    const base = { reason: "login_required", message: "Upload a cookie file." };
    assert.deepEqual(describeAuthWarning({ ...base, cookies_configured: false }), {
        title: "Login required",
        message: "Upload a cookie file.",
        showSettingsLink: true,
    });
    assert.equal(describeAuthWarning({ ...base, cookies_configured: true }).title, "Access still denied");
    assert.deepEqual(describeAuthWarning({ reason: "livestream", message: "No live." }), {
        title: "Livestream",
        message: "No live.",
        showSettingsLink: false,
    });
    assert.equal(describeAuthWarning({ title: "ok" }), null);
    assert.equal(describeAuthWarning({ reason: "login_required" }), null);
    assert.equal(describeAuthWarning(null), null);
});

test("only a rejected URL blocks Start Download; an unavailable preview does not", async () => {
    // Same shape as api.js's ApiHttpError, which is module-private.
    const httpError = (status) => Object.assign(new Error(`HTTP ${status}`), { name: "ApiHttpError", status });
    const { isPreviewRejection } = await import("../../app/static/js/utils.js");

    assert.equal(isPreviewRejection(httpError(400)), true);
    for (const status of [401, 404, 429, 500, 502, 503]) {
        assert.equal(isPreviewRejection(httpError(status)), false, `HTTP ${status}`);
    }
    assert.equal(isPreviewRejection(new TypeError("Failed to fetch")), false);
    assert.equal(isPreviewRejection(new DOMException("timed out", "TimeoutError")), false);
    assert.equal(isPreviewRejection({ status: "400" }), false);
    assert.equal(isPreviewRejection(null), false);
});

test("describeAuthWarning links settings only for platforms with cookie support", async () => {
    const { describeAuthWarning } = await import("../../app/static/js/utils.js");
    const base = { reason: "login_required", message: "Sign-in required." };

    assert.equal(describeAuthWarning({ ...base, platform: "vimeo" }).showSettingsLink, false);
    assert.equal(describeAuthWarning({ ...base, platform: "youtube" }).showSettingsLink, true);
    assert.equal(describeAuthWarning(base).showSettingsLink, true);
});

test("createLatestGuard lets only the newest read render when responses arrive in reverse order", async () => {
    const startRead = createLatestGuard();
    const rendered = [];
    const pending = [];
    const read = async (label) => {
        const isLatest = startRead();
        const value = await new Promise((resolve) => pending.push(() => resolve(label)));
        if (isLatest()) rendered.push(value);
    };

    const first = read("first");
    const second = read("second");
    pending[1]();
    await second;
    pending[0]();
    await first;

    assert.deepEqual(rendered, ["second"]);
});

test("createLatestGuard keeps a read current until a newer one starts", () => {
    const startRead = createLatestGuard();
    const isLatest = startRead();
    assert.equal(isLatest(), true);
    startRead();
    assert.equal(isLatest(), false);
});
test("refreshJobStats renders only the latest of overlapping reads", async () => {
    const writes = [];
    const makeNode = () => ({
        hidden: false,
        set textContent(value) {
            writes.push(value);
        },
    });
    const valueNode = makeNode();
    const unitNode = makeNode();
    const card = {
        dataset: { statKey: "total_jobs" },
        querySelector: (selector) => (selector === "[data-stat-value]" ? valueNode : unitNode),
    };
    const row = { querySelectorAll: () => [card] };
    const savedDocument = { ...globalThis.document };
    const savedFetch = globalThis.fetch;
    const resolvers = [];
    globalThis.window = {
        matchMedia: () => ({ matches: false, addEventListener() {} }),
        addEventListener() {},
        getComputedStyle: () => ({ display: "grid" }),
    };
    globalThis.document.getElementById = () => null;
    globalThis.document.querySelectorAll = () => [];
    globalThis.document.querySelector = (selector) => (selector === ".settings-job-stats" ? row : null);
    globalThis.fetch = () => new Promise((resolve) => resolvers.push(resolve));
    try {
        const { refreshJobStats } = await import("../../app/static/js/settings.js");
        const first = refreshJobStats();
        const second = refreshJobStats();
        await new Promise((resolve) => setImmediate(resolve));
        for (const resolve of resolvers) {
            resolve(new Response(JSON.stringify({ total_jobs: 7 }), { status: 200, headers: { "content-type": "application/json" } }));
        }
        await Promise.all([first, second]);
        assert.deepEqual(writes, ["7", ""]);
    } finally {
        globalThis.fetch = savedFetch;
        delete globalThis.window;
        for (const key of ["getElementById", "querySelectorAll"]) delete globalThis.document[key];
        globalThis.document.querySelector = savedDocument.querySelector;
    }
});
