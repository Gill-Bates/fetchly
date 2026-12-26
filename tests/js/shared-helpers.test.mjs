//
// tests/js/shared-helpers.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { FakeElement } from "./helpers/fake-dom.mjs";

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

function settingsHarness() {
    const ids = ["adminUsername", "adminPassword", "adminPasswordConfirm", "passwordError", "lalalAuthModal",
        "lalalAuthAlert", "lalalAuthForm", "lalalAuthSuccess", "lalalAuthEmail", "lalalAuthUseKeyBtn",
        "lalalAuthUseKeySpinner", "lalalActivationKey"];
    const nodes = new Map(ids.map((id) => {
        const node = new FakeElement("input");
        node.id = id;
        node.removeAttribute = (name) => node.attributes.delete(name);
        node.reportValidity = () => true;
        return [id, node];
    }));
    const timers = new Map();
    const pending = [];
    let timerId = 0;
    const context = {
        createLatestGuard, toErrorMessage, AbortController, DOMException, UPDATE_STATE_VIEW: {},
        document: { getElementById: (id) => nodes.get(id) || null, querySelector: () => null, querySelectorAll: () => [], addEventListener() {} },
        window: { matchMedia: () => ({ matches: false }), addEventListener() {},
            setTimeout: (callback, delay) => { timers.set(++timerId, { callback, delay }); return timerId; },
            clearTimeout: (id) => timers.delete(id) },
        getCsrfToken: () => "test-token", showToast() {}, statusReads: 0, hides: 0,
        bootstrap: { Modal: { getInstance: () => ({ hide: () => { context.hides += 1; } }) } },
        fetch: () => new Promise((resolve, reject) => pending.push({ resolve, reject })),
    };
    const source = readFileSync(new URL("../../app/static/js/settings.js", import.meta.url), "utf8")
        .replace(/^import[\s\S]*?;\s*$/gm, "").replace(/^export /gm, "")
        .replace(/localizeValues\(document\);\s*init\(\);\s*$/, "");
    runInNewContext(`${source}\nloadLalalStatus = async () => { statusReads += 1; };
        globalThis.actions = {bindLalalEvents, bindSettingsInputs, saveCredentials, validateCredentials, setPasswordError, pasteCookies, bindSettingsTabsPersistence, bindSettingsTabsScrollFade};`, context);
    context.actions.bindLalalEvents();
    return { context, nodes, timers, pending };
}

const flushSettings = () => new Promise((resolve) => setImmediate(resolve));

function settingsTabsHarness(storage) {
    const harness = settingsHarness();
    const { context, nodes } = harness;
    const tabs = new FakeElement("ul");
    const buttons = ["General", "Processing", "Integrations", "Security", "System", "Changelog"].map((name) => {
        const button = new FakeElement("button");
        button.setAttribute("data-bs-target", `#settings${name}Panel`);
        return button;
    });
    tabs.querySelectorAll = () => buttons;
    nodes.set("settingsTabs", tabs);
    context.window.sessionStorage = storage;
    context.bootstrap.Tab = {
        getOrCreateInstance: (button) => ({ show: () => {
            for (const candidate of buttons) candidate.classList.toggle("active", candidate === button);
            button.dispatchEvent("shown.bs.tab");
        } }),
    };
    buttons[0].classList.add("active");
    return { ...harness, buttons };
}

test("Settings restores every shown tab on reload, including General and Changelog", () => {
    const values = new Map();
    const storage = { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
    for (const index of [1, 2, 3, 4, 5, 0]) {
        const { context, buttons } = settingsTabsHarness(storage);
        context.actions.bindSettingsTabsPersistence();
        context.bootstrap.Tab.getOrCreateInstance(buttons[index]).show();
        const reloaded = settingsTabsHarness(storage);
        reloaded.context.actions.bindSettingsTabsPersistence();
        assert.equal(reloaded.buttons[index].classList.contains("active"), true);
        assert.equal(reloaded.buttons.filter((button) => button.classList.contains("active")).length, 1);
    }
});

test("Settings ignores unknown stored targets and tolerates denied storage reads and writes", () => {
    for (const saved of [null, "#removedPanel", "#settingsSystemPanel, #settingsGeneralPanel", "["]) {
        const { context, buttons } = settingsTabsHarness({ getItem: () => saved, setItem() {} });
        context.actions.bindSettingsTabsPersistence();
        assert.equal(buttons[0].classList.contains("active"), true);
    }
    for (const storage of [undefined, {
        getItem() { throw new Error("Storage denied"); },
        setItem() { throw new Error("Quota exceeded"); },
    }]) {
        const { context, buttons } = settingsTabsHarness(storage);
        assert.doesNotThrow(() => context.actions.bindSettingsTabsPersistence());
        assert.doesNotThrow(() => context.bootstrap.Tab.getOrCreateInstance(buttons[4]).show());
        assert.equal(buttons[4].classList.contains("active"), true);
    }
    const { context, buttons } = settingsTabsHarness({ getItem: () => null, setItem() {} });
    Object.defineProperty(context.window, "sessionStorage", { get() { throw new Error("Storage unavailable"); } });
    assert.doesNotThrow(() => context.actions.bindSettingsTabsPersistence());
    assert.doesNotThrow(() => context.bootstrap.Tab.getOrCreateInstance(buttons[5]).show());
});

test("Settings reveals focused and restored tabs by scrolling only the strip in both directions", () => {
    const storage = { getItem: () => "#settingsChangelogPanel", setItem() {} };
    const { context, nodes, buttons } = settingsTabsHarness(storage);
    const tabs = nodes.get("settingsTabs");
    tabs.scrollLeft = 0;
    tabs.scrollTop = 17;
    tabs.clientLeft = 0;
    tabs.clientWidth = 300;
    tabs.scrollWidth = 600;
    tabs.getBoundingClientRect = () => ({ left: 12, right: 312 });
    buttons.forEach((button, index) => {
        button.getBoundingClientRect = () => ({ left: 12 + index * 100 - tabs.scrollLeft, right: 112 + index * 100 - tabs.scrollLeft });
        button.scrollIntoView = () => assert.fail("Tab visibility must not scroll ancestor containers");
    });
    context.actions.bindSettingsTabsScrollFade();
    assert.equal(tabs.classList.contains("is-at-start"), true);
    context.actions.bindSettingsTabsPersistence();
    assert.equal(tabs.scrollLeft, 300, "restored Changelog is revealed at the end");
    assert.equal(tabs.classList.contains("is-at-end"), true);
    buttons[4].dispatchEvent("focus");
    assert.equal(tabs.scrollLeft, 300, "already visible pills do not move the strip");
    buttons[0].dispatchEvent("focus");
    assert.equal(tabs.scrollLeft, 0, "backward focus reveals General");
    buttons[4].dispatchEvent("focus");
    assert.equal(tabs.scrollLeft, 200, "forward focus reveals System");
    assert.equal(tabs.classList.contains("is-at-start"), false);
    assert.equal(tabs.classList.contains("is-at-end"), false);
    assert.equal(tabs.scrollTop, 17, "vertical strip position remains unchanged");
});

test("cookie invoker readiness follows dialog settlement and the outstanding write", async () => {
    for (const outcome of ["success", "failure", "unavailable"]) {
        const { context, pending } = settingsHarness();
        const pasteBtn = new FakeElement("button");
        const removeBtn = new FakeElement("button");
        context.tile = { pasteBtn, removeBtn, section: { querySelector: () => ({ textContent: "YouTube" }) } };
        runInNewContext("cookieTileElements = () => tile; renderCookieStatus = () => {};", context);
        let options;
        let dismiss;
        context.openCookiePasteDialog = (next) => {
            options = next;
            if (outcome === "unavailable") return Promise.reject(new Error("Dialog unavailable"));
            return new Promise((resolve) => { dismiss = resolve; });
        };
        const operation = context.actions.pasteCookies("youtube");
        assert.equal(options.invoker, pasteBtn);
        let ready = false;
        options.readinessPromise.then(() => {
            assert.equal(pasteBtn.disabled, false);
            assert.equal(removeBtn.disabled, false);
            ready = true;
        });
        assert.equal(pasteBtn.disabled, true);
        if (outcome !== "unavailable") {
            const write = options.onSubmit("session=example");
            const observedWrite = write.catch(() => {});
            dismiss(false);
            await flushSettings();
            assert.equal(ready, false, "dismissal does not release an outstanding write");
            assert.equal(pasteBtn.disabled, true);
            if (outcome === "success") pending[0].resolve(new Response("{}", { headers: { "content-type": "application/json" } }));
            else pending[0].reject(new Error("Write failed"));
            await observedWrite;
        }
        await operation;
        await options.readinessPromise;
        assert.equal(ready, true, "settlement never depends on invoker readiness");
    }
});

test("Lalal outcomes and delayed dismissal belong only to their current opening and request", async () => {
    for (const outcome of ["success", "failure"]) {
        const { context, nodes, timers, pending } = settingsHarness();
        const modal = nodes.get("lalalAuthModal");
        const email = nodes.get("lalalAuthEmail");
        const key = nodes.get("lalalActivationKey");
        const button = nodes.get("lalalAuthUseKeyBtn");
        modal.dispatchEvent("show.bs.modal");
        email.value = "first@example.test"; key.value = "first-key";
        nodes.get("lalalAuthForm").dispatchEvent("submit", { preventDefault() {} });
        modal.dispatchEvent("hide.bs.modal"); modal.dispatchEvent("hidden.bs.modal");
        modal.dispatchEvent("show.bs.modal");
        email.value = "second@example.test"; key.value = "second-key";
        nodes.get("lalalAuthForm").dispatchEvent("submit", { preventDefault() {} });
        if (outcome === "success") pending[0].resolve(new Response("{}", { headers: { "content-type": "application/json" } }));
        else pending[0].reject(new Error("Old request failed"));
        await flushSettings();
        assert.equal(key.value, "second-key");
        assert.equal(button.disabled, true, "old finally cannot release the new request");
        assert.equal(nodes.get("lalalAuthAlert").textContent, "");
        assert.equal(context.hides, 0);
        assert.equal(context.statusReads, outcome === "success" ? 1 : 0);
        pending[1].resolve(new Response("{}", { headers: { "content-type": "application/json" } }));
        await flushSettings();
        assert.equal(key.value, "");
        assert.equal(button.disabled, false);
        const delayed = [...timers.entries()].find(([, timer]) => timer.delay === 2000);
        assert.ok(delayed);
        modal.dispatchEvent("hide.bs.modal"); modal.dispatchEvent("hidden.bs.modal");
        assert.equal(timers.has(delayed[0]), false, "close cancels its owned timer");
        modal.dispatchEvent("show.bs.modal");
        key.value = "third-key";
        delayed[1].callback();
        assert.equal(context.hides, 0, "even a queued old timer cannot close a new opening");
        assert.equal(key.value, "third-key");
    }
});

test("closing Lalal clears only its credentials and preserves paired admin drafts and enable intent", () => {
    const { context, nodes } = settingsHarness();
    nodes.get("adminUsername").value = "admin";
    nodes.get("adminPassword").value = "draft-password";
    nodes.get("adminPasswordConfirm").value = "draft-password";
    runInNewContext("authEnablePending = true;", context);
    nodes.get("lalalAuthEmail").value = "account@example.test";
    nodes.get("lalalActivationKey").value = "activation-key";
    nodes.get("lalalAuthModal").dispatchEvent("hide.bs.modal");
    nodes.get("lalalAuthModal").dispatchEvent("hidden.bs.modal");
    assert.equal(nodes.get("lalalAuthEmail").value, "");
    assert.equal(nodes.get("lalalActivationKey").value, "");
    const validation = context.actions.validateCredentials();
    assert.equal(validation.data.admin_password, "draft-password");
    assert.equal(nodes.get("adminPasswordConfirm").value, "draft-password");
    assert.equal(validation.data.enable_authentication, true);
});

test("credential errors describe and invalidate the relevant field without losing hint IDs", async () => {
    const { context, nodes } = settingsHarness();
    const username = nodes.get("adminUsername");
    const password = nodes.get("adminPassword");
    const confirmation = nodes.get("adminPasswordConfirm");
    username.setAttribute("aria-describedby", "adminUsernameHint");
    password.setAttribute("aria-describedby", "adminPasswordHint passwordError");
    confirmation.setAttribute("aria-describedby", "passwordError");
    password.value = confirmation.value = "draft-password";
    username.value = "invalid123";
    await context.actions.saveCredentials();
    assert.equal(username.getAttribute("aria-invalid"), "true");
    assert.equal(username.getAttribute("aria-describedby"), "adminUsernameHint passwordError");
    assert.equal(password.getAttribute("aria-invalid"), null);
    assert.equal(confirmation.getAttribute("aria-invalid"), null);
    assert.equal(password.getAttribute("aria-describedby"), "adminPasswordHint");
    assert.equal(nodes.get("passwordError").textContent, "Username may only contain letters, hyphens and underscores");
    context.actions.bindSettingsInputs();
    username.value = "admin";
    username.dispatchEvent("input");
    assert.equal(username.getAttribute("aria-invalid"), null);
    password.value = "short";
    await context.actions.saveCredentials();
    assert.equal(username.getAttribute("aria-invalid"), null);
    assert.equal(password.getAttribute("aria-invalid"), "true");
    assert.equal(confirmation.getAttribute("aria-invalid"), "true");
    assert.equal(password.getAttribute("aria-describedby"), "adminPasswordHint passwordError");
});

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
