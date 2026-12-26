//
// tests/js/update-status.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { FakeElement, installFakeDom } from "./helpers/fake-dom.mjs";

installFakeDom({ withBootstrap: false });

const { UPDATE_STATE_VIEW, applyUpdateBadge, renderUpdateState, resolveUpdateState } = await import(
    "../../app/static/js/update-status.js"
);

const COMPONENTS = ["ytdlp", "ytdlp_ejs", "js_runtime", "ffmpeg", "wavesurfer"];

function makeCell() {
    const cell = new FakeElement("dd");
    const badge = new FakeElement("a");
    badge.hidden = true;
    badge.href = "#";
    badge.removeAttribute = (name) => {
        badge.attributes.delete(name);
        if (name === "href") delete badge.href;
    };
    const status = new FakeElement("span");
    status.dataset = { state: "checking" };
    const icon = new FakeElement("span");
    const text = new FakeElement("span");
    status.append(icon, text);
    const parts = new Map([
        ["[data-update-badge]", badge],
        ["[data-update-status]", status],
        ["[data-update-status-icon]", icon],
        ["[data-update-status-text]", text],
    ]);
    cell.querySelector = (selector) => parts.get(selector) ?? null;
    status.querySelector = (selector) => parts.get(selector) ?? null;
    return { cell, badge, status, icon, text };
}

for (const key of COMPONENTS) {
    const label = `component ${key}`;
    const info = (extra) => ({ label: key, latest: "9.9.9", url: `https://example.test/${key}`, ...extra });

    test(`${label}: checking state`, () => {
        const { cell, badge, status, text, icon } = makeCell();
        renderUpdateState(cell, "checking");
        assert.equal(badge.hidden, true);
        assert.equal(status.hidden, false);
        assert.equal(status.dataset.state, "checking");
        assert.equal(text.textContent, "Checking…");
        assert.equal(icon.textContent, "sync");
    });

    test(`${label}: up to date`, () => {
        const { cell, badge, status, text } = makeCell();
        applyUpdateBadge(cell, info({ status: "current", update_available: false }));
        assert.equal(badge.hidden, true);
        assert.equal(status.hidden, false);
        assert.equal(status.dataset.state, "current");
        assert.equal(text.textContent, "Up to date");
    });

    test(`${label}: update available links to the release page`, () => {
        const { cell, badge, status } = makeCell();
        applyUpdateBadge(cell, info({ status: "available", update_available: true }));
        assert.equal(badge.hidden, false);
        assert.equal(badge.href, `https://example.test/${key}`);
        assert.match(badge.getAttribute("aria-label"), /9\.9\.9 is available/);
        assert.equal(status.hidden, true);
    });

    test(`${label}: unknown when the source is unreachable`, () => {
        const { cell, badge, status, text } = makeCell();
        applyUpdateBadge(cell, { label: key, latest: "", status: "unknown", update_available: false });
        assert.equal(badge.hidden, true);
        assert.equal(status.dataset.state, "unknown");
        assert.equal(text.textContent, "Check unavailable");
    });
}

test("a stale available badge is hidden again when the state changes", () => {
    const { cell, badge } = makeCell();
    applyUpdateBadge(cell, { latest: "2", url: "https://example.test/release", status: "available", update_available: true });
    assert.equal(badge.hidden, false);
    renderUpdateState(cell, "checking");
    assert.equal(badge.hidden, true);
    assert.equal(badge.href, undefined);
});

test("resolveUpdateState falls back for payloads without a status field", () => {
    assert.equal(resolveUpdateState(undefined), "unknown");
    assert.equal(resolveUpdateState({ latest: "1", update_available: true }), "available");
    assert.equal(resolveUpdateState({ latest: "1", update_available: false }), "current");
    assert.equal(resolveUpdateState({ latest: "", update_available: false }), "unknown");
});

const STATES = [
    ["checking", null],
    ["current", { label: "x", latest: "1", status: "current", url: "u" }],
    ["available", { label: "x", latest: "2", status: "available", update_available: true, url: "https://example.test/release" }],
    ["prerelease", null],
    ["unknown", { label: "x", latest: "", status: "unknown", url: "u" }],
];

test("every state renders icon and text from the one shared view table", () => {
    for (const [state, info] of STATES) {
        const { cell, badge, status, icon, text } = makeCell();
        renderUpdateState(cell, state, info);
        const view = UPDATE_STATE_VIEW[state];
        if (state === "available") {
            // The link badge carries the icon/text in the markup; the status label is hidden.
            assert.equal(badge.hidden, false);
            assert.equal(status.hidden, true);
            continue;
        }
        assert.equal(status.hidden, false, state);
        assert.equal(status.dataset.state, state);
        assert.equal(icon.textContent, view.icon, state);
        assert.equal(text.textContent, view.text, state);
    }
});

test("update links reject non-HTTPS URLs and clear an earlier active link", () => {
    const { cell, badge, status, text } = makeCell();
    for (const url of ["javascript:alert(1)", "java\nscript:alert(1)", "data:text/html,hi", "http://example.test/", "//example.test/", "not a URL", "", null]) {
        renderUpdateState(cell, "available", { latest: "2", url: "https://example.test/release" });
        renderUpdateState(cell, "available", { latest: "2", url });
        assert.equal(badge.hidden, true, String(url));
        assert.equal(badge.href, undefined, String(url));
        assert.equal(status.hidden, false);
        assert.equal(text.textContent, "Update available");
    }
});

test("accepted HTTPS update links retain their exact destination", () => {
    const { cell, badge } = makeCell();
    const url = "https://example.test/releases/tag/v2%2Fstable?view=notes#changes";
    renderUpdateState(cell, "available", { latest: "2", url });
    assert.equal(badge.href, url);
});

test("an unknown state explains whether the installed or the latest version is missing", () => {
    const { cell, status } = makeCell();
    renderUpdateState(cell, "unknown", { reason: "installed_unknown" });
    assert.match(status.title, /installed version/);
    renderUpdateState(cell, "unknown", { reason: "latest_unknown" });
    assert.match(status.title, /latest upstream version/);
    renderUpdateState(cell, "unknown", {});
    assert.equal(status.title, "");
});

const template = readFileSync(new URL("../../app/templates/settings.html", import.meta.url), "utf8");
const css = readFileSync(new URL("../../app/static/style.css", import.meta.url), "utf8");

test("settings.html gives every component cell the same badge and status markup", () => {
    const cells = [...template.matchAll(/<dd class="settings-version-cell" data-update-component="(\w+)">([\s\S]*?)<\/dd>/g)];
    assert.deepEqual(cells.map((m) => m[1]), COMPONENTS);
    const normalise = (html) => html.replace(/\{\{[\s\S]*?\}\}/g, "").replace(/\s+/g, " ").trim();
    const first = normalise(cells[0][2]);
    for (const [, key, body] of cells) {
        assert.equal(normalise(body), first, key);
    }
    assert.match(first, /class="settings-update-badge"/);
    assert.match(first, /class="settings-update-status"/);
});

test("the badge classes share one geometry rule and define a colour per state", () => {
    const shared = css.match(/\.settings-update-badge,\s*\.settings-update-status \{([^}]*)\}/);
    assert.ok(shared, "shared badge rule missing");
    for (const prop of ["padding", "border:", "border-radius", "font-size", "min-height", "line-height"]) {
        assert.ok(shared[1].includes(prop), prop);
    }
    assert.match(css, /\.settings-update-status\[data-state="current"\]/);
    // No second, parallel set of per-state geometry.
    assert.doesNotMatch(css, /\.settings-update-status\[data-state="[a-z]+"\][^{]*\{[^}]*padding/);
});

test("the fetchly check is the first component row and keeps its update hooks", () => {
    const list = template.match(/<dl class="settings-info-row-group">\s*<div class="settings-info-row settings-app-update"[\s\S]*?<\/dl>/)?.[0];
    assert.ok(list, "Fetchly row is not the first component row");
    const row = list.slice(0, list.indexOf('data-update-component="ytdlp"'));
    assert.match(row, /<dt>Fetchly<\/dt>/);
    assert.match(row, /data-app-update-refresh aria-label="Check for updates"/);
    assert.equal((row.match(/data-app-update-status/g) || []).length, 1);
    assert.match(row, /data-app-update-current>/);
    assert.match(row, /data-app-update-latest>/);
    assert.match(row, /data-app-update-link[^>]*\bhidden\b/);
    assert.doesNotMatch(template, /settings-update-card/);
});

test("only the loading and checking states animate; the update-available icon never rotates", () => {
    const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)];
    const animated = rules
        .filter(([, , body]) => /animation\s*:\s*(?!none)[^;]*settings-app-update-spin/.test(body))
        .flatMap(([, selectors]) => selectors.split(",").map((selector) => selector.trim()));
    assert.ok(animated.length > 0, "spin rule not found");
    for (const selector of animated) {
        assert.match(selector, /\[data-state="(checking|loading)"\]/, selector);
        assert.doesNotMatch(selector, /\[data-state="available"\]|settings-update-badge/, selector);
    }
});
