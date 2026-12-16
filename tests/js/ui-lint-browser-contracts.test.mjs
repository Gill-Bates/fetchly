//
// tests/js/ui-lint-browser-contracts.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
//

// Pure parts of the browser contract checks: CSS capability probing (a profile
// whose engine lacks :has() must fail, not skip), the contrast maths behind the
// focus-ring measurement, and the engine matrix.

import assert from "node:assert/strict";
import test from "node:test";

const { CSS_CAPABILITIES, cssCapabilityFailures, probeCssCapabilities, resolveCapabilityNames } =
    await import("../../tools/ui-lint/lib/css-capabilities.mjs");
const { contrastRatio, flattenColor, parseCssColor } = await import("../../tools/ui-lint/lib/contrast.mjs");
const { DEVICE_PROFILES } = await import("../../tools/ui-lint/run-ui-lint.mjs");
const { CONTRACT_MATRIX } = await import("../../tools/ui-lint/run-browser-contracts.mjs");

// Runs the page callback in this process against a stubbed CSS global.
const fakePage = (supports) => ({
    evaluate: async (fn, arg) => {
        const previous = globalThis.CSS;
        globalThis.CSS = supports === null ? undefined : { supports };
        try {
            return fn(arg);
        } finally {
            globalThis.CSS = previous;
        }
    },
});

test("every device profile requires :has() and names a known capability", () => {
    for (const [device, profile] of Object.entries(DEVICE_PROFILES)) {
        assert.ok(resolveCapabilityNames(profile.cssCapabilities).includes("has"), `${device} does not require :has()`);
    }
});

test("an empty or unknown capability list fails loudly", () => {
    assert.throws(() => resolveCapabilityNames(undefined), /at least one/);
    assert.throws(() => resolveCapabilityNames([]), /at least one/);
    assert.throws(() => resolveCapabilityNames(["subgrid-typo"]), /Unknown CSS capability/);
});

test("the probe evaluates the :has() query in the engine", async () => {
    const asked = [];
    const probe = await probeCssCapabilities(fakePage((query) => { asked.push(query); return true; }), ["has"]);
    assert.deepEqual(probe, { has: true });
    assert.deepEqual(asked, [CSS_CAPABILITIES.has.query]);
    assert.deepEqual(cssCapabilityFailures(probe, "webkit"), []);
});

test("an engine without :has() or without CSS.supports is reported as a failure", async () => {
    for (const supports of [() => false, null]) {
        const probe = await probeCssCapabilities(fakePage(supports), ["has"]);
        assert.deepEqual(probe, { has: false });
        const failures = cssCapabilityFailures(probe, "firefox");
        assert.equal(failures.length, 1);
        assert.match(failures[0], /firefox lacks :has\(\) selector/);
    }
});

test("contrast ratio follows WCAG 2.2", () => {
    const black = { r: 0, g: 0, b: 0 };
    const white = { r: 255, g: 255, b: 255 };
    assert.equal(Math.round(contrastRatio(black, white) * 100) / 100, 21);
    assert.equal(contrastRatio(white, white), 1);
    assert.equal(contrastRatio(black, white), contrastRatio(white, black));
});

test("computed colour formats parse and translucent colours flatten over their backdrop", () => {
    assert.deepEqual(parseCssColor("rgb(129, 140, 248)"), { r: 129, g: 140, b: 248, a: 1 });
    assert.deepEqual(parseCssColor("rgba(0, 0, 0, 0.5)"), { r: 0, g: 0, b: 0, a: 0.5 });
    const srgb = parseCssColor("color(srgb 1 0 0 / 50%)");
    assert.deepEqual([srgb.r, srgb.g, srgb.b, srgb.a], [255, 0, 0, 0.5]);
    assert.equal(parseCssColor("oklch(0.5 0.1 200)"), null);
    assert.deepEqual(flattenColor({ r: 255, g: 255, b: 255, a: 0.5 }, { r: 0, g: 0, b: 0 }), { r: 127.5, g: 127.5, b: 127.5, a: 1 });
});

test("the contract matrix covers all three engines, forced colours and known profiles", () => {
    const engines = new Set(CONTRACT_MATRIX.map((row) => row.engine));
    assert.deepEqual([...engines].sort(), ["chromium", "firefox", "webkit"]);
    for (const row of CONTRACT_MATRIX) {
        assert.ok(DEVICE_PROFILES[row.device], `${row.name} names unknown device '${row.device}'`);
    }
    for (const engine of engines) {
        assert.ok(CONTRACT_MATRIX.some((row) => row.engine === engine && row.forcedColors), `${engine} has no forced-colors row`);
    }
    assert.equal(new Set(CONTRACT_MATRIX.map((row) => row.name)).size, CONTRACT_MATRIX.length);
});
