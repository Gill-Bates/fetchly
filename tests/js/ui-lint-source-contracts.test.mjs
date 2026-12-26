//
// tests/js/ui-lint-source-contracts.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

// The contracts only earn their keep if a broken implementation fails them,
// so each case mutates the real source and expects the verdict to flip.
//

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const {
    pagingOffsetContractBroken,
    settingsStatusReadsUnversioned,
    hintStyleContractBroken,
    hintSpacingContractBroken,
    hasHandwrittenAssetVersion,
    collectSourceContractMetrics,
    sourceContractViolations,
    SOURCE_CONTRACT_KEYS,
    SOURCE_CONTRACT_FILES,
} = await import("../../tools/ui-lint/lib/source-contracts.mjs");

const read = (name) => readFile(new URL(`../../app/static/js/${name}`, import.meta.url), "utf8");
const jobs = await read("jobs.js");
const settings = await read("settings.js");
const css = await readFile(new URL("../../app/static/style.css", import.meta.url), "utf8");
const settingsTemplate = await readFile(new URL("../../app/templates/settings.html", import.meta.url), "utf8");

test("processing stacks its cards in one column", () => {
    const processing = settingsTemplate.split('id="settingsProcessingPanel"')[1].split("</section>")[0];
    assert.match(processing, /<div class="settings-grid settings-grid--cols-1">/);
    assert.equal((processing.match(/settings-grid-item--titled/g) ?? []).length, 2);
    assert.ok(processing.indexOf("Output format") < processing.indexOf("Watermark"));
    const rules = css.replace(/\/\*[\s\S]*?\*\//g, "");
    assert.match(rules, /\.settings-grid--cols-1\s*\{\s*grid-template-columns:\s*minmax\(0, 1fr\);/);
    assert.match(rules, /@media \(max-width: 767\.98px\)\s*\{[\s\S]*?\.settings-grid\s*\{\s*grid-template-columns: 1fr;/);
});

test("integrations keeps Lalal and Cookies first with Platforms spanning the second row", () => {
    const integrations = settingsTemplate.split('id="settingsIntegrationsPanel"')[1].split("</section>")[0];
    assert.match(integrations, /<div class="integrations-layout settings-grid settings-grid--cols-2">/);
    assert.deepEqual(
        [...integrations.matchAll(/class="integrations-col integrations-col--([^"]+)"/g)].map((match) => match[1]),
        ["lalal", "cookies", "platforms"],
    );
    const rules = css.replace(/\/\*[\s\S]*?\*\//g, "");
    assert.match(rules, /\.integrations-col--platforms\s*\{\s*grid-column: 1 \/ -1;/);
    assert.match(rules, /#cookieTiles\.settings-grid--cols-2\s*\{\s*grid-template-columns: minmax\(0, 1fr\);\s*\}\s*@media/);
    assert.doesNotMatch(rules, /\.integrations-layout\s*\{[^}]*grid-template-columns:/);
});

test("Changelog has its own labelled panel immediately after System", () => {
    const tabs = [...settingsTemplate.matchAll(/<button\b([^>]*\brole="tab"[^>]*)>([^<]+)<\/button>/g)]
        .map(([, attributes, label]) => ({ attributes, label: label.trim() }));
    const systemIndex = tabs.findIndex(({ label }) => label === "System");
    assert.ok(systemIndex >= 0);
    assert.equal(tabs[systemIndex + 1]?.label, "Changelog");
    assert.equal(tabs.filter(({ label }) => label === "Changelog").length, 1);
    const changelogTab = tabs[systemIndex + 1];
    const target = changelogTab.attributes.match(/aria-controls="([^"]+)"/)?.[1];
    const tabId = changelogTab.attributes.match(/\bid="([^"]+)"/)?.[1];
    assert.ok(target);
    assert.ok(tabId);
    assert.ok(changelogTab.attributes.includes(`data-bs-target="#${target}"`));
    const panel = [...settingsTemplate.matchAll(/<section\b([^>]*\brole="tabpanel"[^>]*)>([\s\S]*?)<\/section>/g)]
        .find(([, attributes]) => attributes.includes(`id="${target}"`));
    assert.ok(panel);
    assert.ok(panel[1].includes(`aria-labelledby="${tabId}"`));
    assert.match(panel[2], /data-changelog/);
    const systemTarget = tabs[systemIndex].attributes.match(/aria-controls="([^"]+)"/)?.[1];
    const system = settingsTemplate.split(`id="${systemTarget}"`)[1].split(`id="${target}"`)[0];
    assert.doesNotMatch(system, /data-changelog|changelog_html/);
});

test("breakpoints: jobs.js matches the compact-surface query, settings.js holds none", () => {
    const query = jobs.match(/const MOBILE_BREAKPOINT = "([^"]+)";/)?.[1];
    assert.ok(query, "MOBILE_BREAKPOINT not found");
    const styleRules = css.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\s+/g, " ");
    assert.ok(
        styleRules.includes(`@media ${query} { .jobs-mobile-list { display: flex; flex-direction: column; } .jobs-desktop-view { display: none; }`),
        "style.css does not swap the jobs surfaces on MOBILE_BREAKPOINT",
    );
    assert.doesNotMatch(settings, /\((?:min|max)-width:/);
});

/** Replaces `needle` exactly once, so a stale mutation fails loudly. */
function mutate(source, needle, replacement) {
    assert.equal(source.split(needle).length, 2, `mutation anchor not unique: ${needle}`);
    return source.replace(needle, replacement);
}

const SEED = "state.nextOffset = state.jobs.length;";

test("the unmodified sources satisfy both contracts", () => {
    assert.equal(pagingOffsetContractBroken(jobs), false);
    assert.equal(settingsStatusReadsUnversioned(settings), false);
});

test("paging: removing the offset seed from init() is caught", () => {
    assert.equal(pagingOffsetContractBroken(mutate(jobs, SEED, "")), true);
});

test("paging: seeding the offset only after trimJobs() is caught", () => {
    const moved = mutate(mutate(jobs, `    ${SEED}\n    trimJobs();\n`, "    trimJobs();\n"), "    trimJobs();\n    renderActiveJobs();", `    trimJobs();\n    ${SEED}\n    renderActiveJobs();`);
    assert.equal(pagingOffsetContractBroken(moved), true);
});

test("paging: a second seed assignment is caught", () => {
    assert.equal(pagingOffsetContractBroken(mutate(jobs, SEED, `${SEED}\n    ${SEED}`)), true);
});

test("paging: a seed outside init() does not count", () => {
    const outside = mutate(jobs, `    ${SEED}\n`, "");
    assert.equal(pagingOffsetContractBroken(`${outside}\nfunction later() {\n    ${SEED}\n}\n`), true);
});

test("paging: a completed page cannot overwrite concurrent prepend increments", () => {
    assert.equal(
        pagingOffsetContractBroken(mutate(jobs, "state.nextOffset += jobs.length;", "state.nextOffset = currentOffset + jobs.length;")),
        true,
    );
});

test("status reads: a missing guard on the success path is caught even if catch keeps one", () => {
    const guard = "that state wins.\n        if (generation !== lalalStatusGeneration) return;\n";
    assert.equal(
        settingsStatusReadsUnversioned(mutate(settings, guard, "that state wins.\n")),
        true,
    );
});

test("status reads: a guard that follows the first repaint is caught", () => {
    const early = mutate(
        settings,
        "        if (generation !== logoStatusGeneration) return;\n        if (res.ok) {\n            renderLogoStatus(payload);",
        "        if (res.ok) {\n            renderLogoStatus(payload);\n        }\n        if (generation !== logoStatusGeneration) return;\n        if (false) {\n            renderLogoStatus(payload);",
    );
    assert.equal(settingsStatusReadsUnversioned(early), true);
});

test("logo upload: dropping the release from its finally block is caught", () => {
    const upload = "    } finally {\n        isLogoBusy = false;\n        setLogoBusy(false);\n        if (logoInputEl";
    assert.equal(
        settingsStatusReadsUnversioned(mutate(settings, upload, "    } finally {\n        setLogoBusy(false);\n        if (logoInputEl")),
        true,
    );
});

test("logo removal: dropping the release from its finally block is caught", () => {
    const remove = "    } finally {\n        isLogoBusy = false;\n        setLogoBusy(false);\n    }\n}\n";
    assert.equal(
        settingsStatusReadsUnversioned(mutate(settings, remove, "    } finally {\n        setLogoBusy(false);\n    }\n}\n")),
        true,
    );
});

test("logo upload: a release outside finally does not count", () => {
    const upload = "    } finally {\n        isLogoBusy = false;\n        setLogoBusy(false);\n        if (logoInputEl";
    const moved = mutate(settings, upload, "    } finally {\n        setLogoBusy(false);\n        if (logoInputEl");
    assert.equal(
        settingsStatusReadsUnversioned(mutate(moved, "    isLogoBusy = true;\n    setLogoBusy(true);\n    try {\n        // A PNG", "    isLogoBusy = true;\n    isLogoBusy = false;\n    setLogoBusy(true);\n    try {\n        // A PNG")),
        true,
    );
});

test("logo removal: losing the busy re-check after the dialog is caught", () => {
    assert.equal(
        settingsStatusReadsUnversioned(mutate(settings, "if (!confirmed || isLogoBusy) return;", "if (!confirmed) return;")),
        true,
    );
});

test("hint styles: the unmodified stylesheet satisfies both CSS contracts", () => {
    assert.equal(hintStyleContractBroken(css), false);
    assert.equal(hintSpacingContractBroken(css), false);
});

test("hint spacing: --space-1 changed from 4px is caught", () => {
    assert.equal(hintSpacingContractBroken(mutate(css, "--space-1: 4px;", "--space-1: 12px;")), true);
});

test("hint spacing: a margin-top that no longer uses the token is caught", () => {
    const broken = mutate(css, "    margin-top: var(--space-1);\n    color: var(--text-hint);", "    margin-top: 4px;\n    color: var(--text-hint);");
    assert.equal(hintSpacingContractBroken(broken), true);
});

test("hint style: display changed inside the icon variant rule is caught", () => {
    const broken = mutate(css, "setting-hint--with-icon {\n    display: inline-flex;", "setting-hint--with-icon {\n    display: block;");
    assert.equal(hintStyleContractBroken(broken), true);
});

test("hint style: a colour missing from the hint rule is not borrowed from a later rule", () => {
    const broken = mutate(css, "    margin-top: var(--space-1);\n    color: var(--text-hint);", "    margin-top: var(--space-1);");
    assert.equal(hintStyleContractBroken(broken), true);
});

test("hint style: a declaration that only sits in a comment does not count", () => {
    const broken = mutate(css, "setting-hint--with-icon {\n    display: inline-flex;", "setting-hint--with-icon {\n    display: block; /* display: inline-flex; */");
    assert.equal(hintStyleContractBroken(broken), true);
});

test("asset versions: hand-written ?v= and &v= tokens are detected", () => {
    assert.equal(hasHandwrittenAssetVersion('<link href="/static/style.css?v=1">'), true);
    assert.equal(hasHandwrittenAssetVersion('<link href="/static/style.css?theme=a&v=1">'), true);
    assert.equal(hasHandwrittenAssetVersion("<link href='/static/style.css?theme=a&amp;v=1'>"), true);
});

test("asset versions: asset_url() and unversioned preloads are accepted", () => {
    assert.equal(hasHandwrittenAssetVersion("<link href=\"{{ asset_url('/static/style.css') }}\">"), false);
    assert.equal(hasHandwrittenAssetVersion('<link rel="preload" href="/static/fonts/a.woff2">'), false);
});

test("collected metrics: all keys in report order, none broken in the real tree", async () => {
    const metrics = await collectSourceContractMetrics();
    assert.deepEqual(Object.keys(metrics).sort(), [...SOURCE_CONTRACT_KEYS].sort());
    assert.deepEqual(Object.values(metrics), Object.values(metrics).map(() => false));
    assert.deepEqual(sourceContractViolations(metrics), []);
});

test("violations: reported in key order, discovered offenders attributed by getter", async () => {
    await collectSourceContractMetrics();
    const all = Object.fromEntries(SOURCE_CONTRACT_KEYS.map((key) => [key, true]));
    const violations = sourceContractViolations(all);
    assert.deepEqual(violations.map(({ key }) => key), [...SOURCE_CONTRACT_KEYS]);
    for (const { key, files } of violations) {
        const declared = SOURCE_CONTRACT_FILES[key];
        assert.deepEqual(files, typeof declared === "function" ? declared() : declared);
    }
    assert.deepEqual(violations.find(({ key }) => key === "scriptElementIdMissingFromMarkup").files, []);
    assert.deepEqual(violations.find(({ key }) => key === "templateAssetVersionHandwritten").files, []);
});
