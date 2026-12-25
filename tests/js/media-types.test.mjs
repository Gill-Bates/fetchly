//
// tests/js/media-types.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import test from "node:test";

// utils.js pulls in config.js, which refuses to load without the page bootstrap data.
const statusContract = { downloadable: [], cancellable: [], retryable: [], terminal: [], progress: [], meta: {} };
globalThis.document = {
    createElement: () => ({}),
    documentElement: {
        dataset: { lalalMaxDurationSeconds: "600", statusContract: JSON.stringify(statusContract) },
    },
};

const { initMediaTypeControls } = await import("../../app/static/js/media-types.js");
const { platformMediaTypes } = await import("../../app/static/js/utils.js");

// Models the browser rule that replacing options selects the first one.
function fakeSelect(entries) {
    const listeners = [];
    const classes = new Set();
    const select = {
        options: [],
        selectedIndex: 0,
        disabled: false,
        classList: { toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)) },
        get value() { return this.options[this.selectedIndex]?.value ?? ""; },
        set value(next) { this.selectedIndex = this.options.findIndex((option) => option.value === next); },
        replaceChildren(...options) {
            this.options = options;
            const selected = options.findIndex((option) => option.defaultSelected);
            this.selectedIndex = selected === -1 ? 0 : selected;
        },
        addEventListener: (_type, listener) => listeners.push(listener),
        change(next) { this.value = next; listeners.forEach((listener) => listener()); },
    };
    select.replaceChildren(...entries.map(([value, textContent]) => ({ value, textContent })));
    return select;
}

function setup() {
    const type = fakeSelect([["video", "Video"], ["audio", "MP3"]]);
    const quality = fakeSelect([["max", "Max"], ["medium", "720p"]]);
    return { type, quality, controls: initMediaTypeControls(type, quality) };
}

const values = (select) => select.options.map((option) => option.value);

test("an audio-only source offers only MP3 in original quality", () => {
    const { type, quality, controls } = setup();
    controls.apply(["audio"]);

    assert.deepEqual(values(type), ["audio"]);
    assert.equal(type.value, "audio");
    assert.equal(type.disabled, false, "a disabled select would drop out of the form data");
    assert.deepEqual(quality.options.map((option) => [option.value, option.textContent]), [["max", "Original"]]);
    assert.equal(quality.disabled, true);
});

test("leaving an audio-only source restores the previous choice", () => {
    const { type, quality, controls } = setup();
    controls.apply(["audio"]);
    controls.apply(["audio"]);
    controls.apply(["video", "audio"]);

    assert.deepEqual(values(type), ["video", "audio"]);
    assert.equal(type.value, "video");
    assert.deepEqual(values(quality), ["max", "medium"]);
    assert.equal(quality.disabled, false);
});

test("restored options retain the server-selected form reset defaults", () => {
    const type = fakeSelect([["video", "Video"], ["audio", "MP3"]]);
    const quality = fakeSelect([["max", "Max"], ["medium", "720p"]]);
    type.options[0].defaultSelected = true;
    quality.options[1].defaultSelected = true;
    const controls = initMediaTypeControls(type, quality);
    controls.apply(["audio"]);
    controls.apply(["video", "audio"]);

    assert.deepEqual(type.options.map((option) => option.defaultSelected), [true, false]);
    assert.deepEqual(quality.options.map((option) => option.defaultSelected), [false, true]);
    assert.equal(quality.value, "medium");
});

test("a missing media_types keeps video on offer", () => {
    const { type, controls } = setup();
    controls.apply(undefined);
    assert.deepEqual(values(type), ["video", "audio"]);
});

test("reapplying unchanged media types preserves the selected quality", () => {
    const { quality, controls } = setup();
    quality.value = "medium";

    controls.apply(["video", "audio"]);
    controls.apply(["video", "audio"]);

    assert.equal(quality.value, "medium");
});

test("choosing MP3 locks the quality", () => {
    const { type, quality } = setup();
    quality.value = "medium";
    type.change("audio");
    assert.equal(quality.value, "max");
    assert.equal(quality.disabled, true);
});

test("an unknown URL is not treated as audio-only", () => {
    assert.deepEqual(platformMediaTypes("https://example.com/x"), ["video", "audio"]);
});
