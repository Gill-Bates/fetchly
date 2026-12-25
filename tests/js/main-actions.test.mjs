//
// tests/js/main-actions.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../../app/static/js/main.js", import.meta.url), "utf8")
    .replace(/^import[\s\S]*?;\s*$/gm, "");

function harness() {
    const calls = [];
    const messages = [];
    let subscriptions = 0;
    let hides = 0;
    const element = () => ({
        dataset: {}, disabled: false, isConnected: true, className: "",
        classList: { contains: () => true, add() { }, remove() { }, toggle() { } },
        prepend() { }, appendChild() { }, remove() { }, setAttribute() { }, querySelector: () => null, addEventListener() { },
    });
    const detail = element();
    const context = vm.createContext({
        AbortController, DOMException, Intl, Map, Set, WeakMap, WeakSet,
        Element: class {}, HTMLElement: class {}, HTMLInputElement: class {},
        TERMINAL_STATUSES: new Set(), DOWNLOADABLE_STATUSES: new Set(), RETRYABLE_STATUSES: new Set(), STATUS_META: {},
        CONFIG: {}, EVENT_NAMES: {},
        window: { addEventListener() { }, matchMedia: () => ({ matches: false, addEventListener() { } }) },
        document: {
            getElementById: (id) => id === "detailModal" ? detail : null,
            querySelector: () => null, querySelectorAll: () => [], addEventListener() { }, createElement: element,
        },
        navigator: { clipboard: { writeText: async () => {} } },
        bootstrap: { Modal: { getOrCreateInstance: () => ({ hide: () => hides++, show() { } }) } },
        createTimeoutSignal: () => ({ signal: undefined, cleanup() { } }),
        getCsrfToken: () => "token", toErrorMessage: (data) => data.detail || "",
        showToast: (message, kind) => messages.push({ message, kind }),
        subscribeToLalalProgress: () => subscriptions++, isSafeRedirect: () => true, triggerDownload() { },
        initMediaTypeControls: () => null, initTrim() { }, localizeValues() { }, setEventStreamEnabled() { },
        setTimeout: () => 1, clearTimeout() { },
        fetch: (url) => new Promise((resolve) => calls.push({ url, resolve })),
    });
    vm.runInContext(source, context);
    context.button = element();
    context.button.dataset = { jobId: "job", stem: "vocals" };
    return { context, calls, messages, counts: () => ({ subscriptions, hides }) };
}

test("duplicate dropdown Share and Lalal clicks issue one POST without a false error", async () => {
    for (const action of ["handleShareJob", "handleLalalSplit"]) {
        const { context, calls, messages, counts } = harness();
        const first = vm.runInContext(`${action}(button)`, context);
        await vm.runInContext(`${action}(button)`, context);
        assert.equal(calls.length, 1, action);
        assert.equal(counts().subscriptions, action === "handleLalalSplit" ? 1 : 0);
        calls[0].resolve({ ok: true, json: async () => ({ url: "https://example.test/share", download_url: "/download" }) });
        await first;
        assert.equal(messages.some(({ kind }) => kind === "danger"), false);
    }
});

test("a failed retry keeps the detail modal open and a successful retry closes it", async () => {
    for (const success of [false, true]) {
        const { context, calls, counts } = harness();
        context.success = success;
        vm.runInContext("getLiveUpdateEpoch = () => 0; applyActionResponse = () => {};", context);
        vm.runInContext('ACTION_HANDLERS["retry-detail"](button, {preventDefault() {}})', context);
        assert.equal(calls.length, 1);
        calls[0].resolve({ ok: success, status: 500, json: async () => success ? { id: "job" } : { detail: "retry failed" } });
        await new Promise((resolve) => setImmediate(resolve));
        assert.equal(counts().hides, success ? 1 : 0);
    }
});
