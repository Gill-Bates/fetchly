//
// tests/js/trim-actions.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../../app/static/js/trim.js", import.meta.url), "utf8")
    .replace(/^import[\s\S]*?;\s*$/gm, "")
    .replace(/^export /gm, "");

function harness(duration, guard = true) {
    const messages = [];
    const calls = [];
    const context = vm.createContext({
        AbortController, URL, Element: class {}, HTMLElement: class {},
        LALAL_MAX_DURATION_SECONDS: 600, LALAL_MAX_DURATION_MINUTES: 10,
        isLalalEnabled: () => true, isLalalDurationGuardEnabled: () => guard,
        readCsrfToken: () => "token", showToast: (message) => messages.push(message),
        reportError() { }, resetLalalLabel() { }, releaseLalalRun() { }, subscribeToLalalProgress() { },
        isSafeRedirect: () => true, triggerDownload() { },
        isSameTrimSelection: () => true,
        buildTrimId: (start, end) => `${start * 1000}_${end * 1000}`,
        formatNumber: (value, options) => new Intl.NumberFormat("en-US", options).format(value),
        toErrorMessage: (data) => data.error || "",
        window: { location: { origin: "https://fetchly.test" }, setTimeout: () => 1, clearTimeout() { } },
        fetch: async (url) => {
            calls.push(url);
            return { ok: true, json: async () => url.startsWith("/api/trim/")
                ? { trim_id: "0_10000", duration }
                : { download_url: "/download/result" } };
        },
    });
    vm.runInContext(source, context);
    vm.runInContext(`
        trimRegion = {start: 0, end: 10}; trimJobId = "job";
        btnDownload = {disabled: false, classList: {toggle() {}}};
        btnVocals = {disabled: false, textContent: "Vocals", dataset: {}};
        btnInstr = {disabled: false, textContent: "Instrumental", dataset: {}};
    `, context);
    return { context, messages, calls };
}

test("server trim duration survives action refresh and blocks unsafe Lalal work", async () => {
    for (const duration of [null, undefined, "10", -1, 601]) {
        const { context, calls, messages } = harness(duration);
        await vm.runInContext('runLalal("vocals")', context);
        assert.equal(calls.length, 1, String(duration));
        assert.ok(messages.some((message) => message.includes("Duration Guard")), String(duration));
        assert.equal(vm.runInContext("trimDurationSeconds", context), duration === 601 ? 601 : null);
    }
});

test("a valid server duration is retained and disabled Duration Guard permits unknown duration", async () => {
    const valid = harness(9.25);
    await vm.runInContext('runLalal("vocals")', valid.context);
    assert.equal(vm.runInContext("trimDurationSeconds", valid.context), 9.25);
    assert.equal(valid.calls.length, 2);
    const disabled = harness(null, false);
    await vm.runInContext('runLalal("vocals")', disabled.context);
    assert.equal(disabled.calls.length, 2);
});

test("the independent backend trim limit disables actions even without Lalal Duration Guard", () => {
    const { context } = harness(10, false);
    vm.runInContext("trimRegion.end = 601; updateSelectionActions();", context);
    assert.equal(vm.runInContext("btnDownload.disabled && btnVocals.disabled && btnInstr.disabled", context), true);
});

test("trim time carries rounded hundredths into the next minute", () => {
    const { context } = harness(10);
    assert.equal(vm.runInContext("formatTime(59.996)", context), "1:00.00");
});

test("trim shortcuts ignore modifiers, composition and editable ancestors without cancelling native keys", () => {
    const { context } = harness(10);
    const actions = [];
    context.actions = actions;
    vm.runInContext(`trimReady = true;
        trimWs = {isPlaying: () => false, pause: () => actions.push("pause"),
            play: () => actions.push("play"), getCurrentTime: () => 5, setTime: () => actions.push("seek")};
        btnLoop = {classList: {toggle() {}}, setAttribute() {}};`, context);
    const target = new context.Element();
    target.closest = () => null;
    for (const key of [" ", "l", "ArrowLeft", "ArrowRight"]) {
        for (const condition of ["ctrlKey", "metaKey", "altKey", "shiftKey", "isComposing", "defaultPrevented", "keyCode"]) {
            let prevented = false;
            context.event = { key, target, [condition]: condition === "keyCode" ? 229 : true,
                preventDefault: () => { prevented = true; } };
            vm.runInContext("handleKeydown(event)", context);
            assert.equal(prevented, false, `${key}: ${condition}`);
        }
    }
    for (const editable of ["self", "ancestor", "native"]) {
        const input = new context.Element();
        input.isContentEditable = editable === "self";
        input.closest = (selector) => {
            if (editable === "ancestor") {
                assert.ok(selector.includes("[contenteditable]"));
                return {};
            }
            return editable === "native" ? {} : null;
        };
        context.event = { key: " ", target: input, preventDefault: () => actions.push("prevent") };
        vm.runInContext("handleKeydown(event)", context);
    }
    assert.deepEqual(actions, []);
    assert.equal(vm.runInContext("isLooping", context), false);
    context.event = { key: " ", target, preventDefault: () => actions.push("prevent") };
    vm.runInContext("handleKeydown(event)", context);
    assert.deepEqual(actions, ["prevent", "play"], "plain non-editable shortcut still works");
});

test("an obsolete opening cannot release the newer modal opening lock", async () => {
    const { context } = harness(10);
    const loads = [];
    context.document = { activeElement: null };
    vm.runInContext(`
        initElements = () => {};
        resetButtons = () => {}; setLoading = () => {};
        destroyWaveSurfer = () => {}; resetBeatGridState = () => {}; applyBeatOptions = () => {};
        trimModal = {show() {}}; trimWaveEl = {}; trimModalEl = {classList: {contains: () => false}};
    `, context);
    context.load = () => new Promise((resolve) => loads.push(resolve));
    vm.runInContext("loadWaveSurfer = load;", context);
    const first = vm.runInContext('openTrimModal("11111111-1111-1111-1111-111111111111")', context);
    vm.runInContext("trimSession += 1; isOpening = false;", context);
    const second = vm.runInContext('openTrimModal("22222222-2222-2222-2222-222222222222")', context);
    loads[0](false);
    await first;
    assert.equal(vm.runInContext("isOpening", context), true);
    loads[1](false);
    await second;
    assert.equal(vm.runInContext("isOpening", context), false);
});
