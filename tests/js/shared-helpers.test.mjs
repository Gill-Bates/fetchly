//
// tests/js/shared-helpers.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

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

test("host metrics keep absent values unknown and poll only across an active System page lifecycle", async () => {
    const source = readFileSync(new URL("../../app/static/js/settings.js", import.meta.url), "utf8");
    const hostSource = source.slice(source.indexOf("const HOST_STATS_POLL_MS"), source.indexOf("function init()"))
        .replace("export async function refreshJobStats", "async function refreshJobStats");
    const { EMPTY_VALUE, formatNumber, humanSize } = await import("../../app/static/js/utils.js");
    const pageListeners = new Map();
    const tabListeners = new Map();
    const intervals = new Map();
    const tiles = new Map(["storage", "cpu", "memory", "uptime"].map((name) => {
        const value = { textContent: "" };
        const unit = { textContent: "", hidden: false };
        return [name, { value, unit, querySelector: (selector) => selector === "[data-stat-value]" ? value : unit,
            toggleAttribute() {}, setAttribute() {} }];
    }));
    let active = true;
    let measurement = null;
    let reads = 0;
    const context = {
        EMPTY_VALUE, formatNumber, humanSize, splitSize,
        document: {
            visibilityState: "visible",
            getElementById: (id) => id === "settingsSystemPanel"
                ? { classList: { contains: () => active } }
                : { addEventListener: (name, handler) => tabListeners.set(name, handler) },
            querySelector: (selector) => tiles.get(selector.match(/data-host-metric="(\w+)"/)?.[1]) || null,
        },
        window: {
            setInterval: (handler) => { intervals.set(handler, handler); return handler; },
            clearInterval: (id) => intervals.delete(id),
            addEventListener: (name, handler) => pageListeners.set(name, handler),
        },
        renderStatTile: (card, { value, unit = "" }) => { card.value.textContent = value; card.unit.textContent = unit; },
        fetchWithTimeout: async () => {
            reads += 1;
            return { res: { ok: true }, payload: {
                storage: { free: measurement, total: 100, percent: 1 },
                cpu: { percent: measurement }, memory: { percent: measurement, used: 1, total: 100 },
            } };
        },
    };
    runInNewContext(`${hostSource}\nbindHostStats();`, context);
    const flush = () => new Promise((resolve) => setImmediate(resolve));
    await flush();
    assert.equal(intervals.size, 1);
    for (const value of [null, undefined, "", "  ", true, false, "bad", NaN, Infinity]) {
        measurement = value;
        intervals.values().next().value();
        await flush();
        for (const key of ["storage", "cpu", "memory"]) {
            assert.equal(tiles.get(key).value.textContent, EMPTY_VALUE, `${key}: ${String(value)}`);
            assert.equal(tiles.get(key).unit.textContent, "");
        }
    }
    for (const value of [0, "0", 25]) {
        measurement = value;
        intervals.values().next().value();
        await flush();
        assert.equal(tiles.get("cpu").value.textContent, formatNumber(Number(value)));
        assert.equal(tiles.get("memory").unit.textContent, "%");
        assert.equal(tiles.get("storage").value.textContent, splitSize(value).value);
    }
    const beforeHide = reads;
    pageListeners.get("pagehide")();
    assert.equal(intervals.size, 0);
    await flush();
    assert.equal(reads, beforeHide);
    active = false;
    pageListeners.get("pageshow")({ persisted: true });
    assert.equal(intervals.size, 0);
    active = true;
    pageListeners.get("pageshow")({ persisted: true });
    tabListeners.get("shown.bs.tab")();
    assert.equal(intervals.size, 1, "restore and shown do not double-schedule");
    await flush();
    assert.equal(reads, beforeHide + 1);
    tabListeners.get("hidden.bs.tab")();
    assert.equal(intervals.size, 0);
});

test("the Fetchly update row enables only HTTPS destinations without rewriting them", async () => {
    const source = readFileSync(new URL("../../app/static/js/settings.js", import.meta.url), "utf8");
    const { isHttpsUpdateUrl } = await import("../../app/static/js/update-status.js");
    const link = { hidden: true, removeAttribute() { delete this.href; } };
    const box = { dataset: {}, setAttribute() {}, querySelector: (selector) => selector === "[data-app-update-link]" ? link : null };
    const context = { box, isHttpsUpdateUrl, APP_UPDATE_STATES: { available: {}, unknown: {} }, updateRefreshLocked: false,
        document: { querySelector: () => null } };
    runInNewContext(source.slice(source.indexOf("function setAppUpdateState("), source.indexOf("function setAppUpdateVersions(")), context);
    for (const url of ["https://example.test/v2%2Fstable#notes", "javascript:alert(1)", "java\nscript:alert(1)", "http://example.test/"]) {
        context.url = url;
        runInNewContext('setAppUpdateState(box, "available", { url });', context);
        if (url.startsWith("https:")) {
            assert.equal(link.href, url);
            assert.equal(link.hidden, false);
        } else {
            assert.equal(link.hidden, true);
            assert.equal(link.href, undefined);
        }
    }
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
