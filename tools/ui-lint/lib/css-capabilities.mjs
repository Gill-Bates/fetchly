//
// tools/ui-lint/lib/css-capabilities.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
//

// style.css depends on `:has()` (DC-OWN-1 shell rules, body.modal-open scroll
// lock). An engine without it drops those rules silently, so a profile that
// needs it must prove support in the page instead of assuming it.

/**
 * CSS features a profile can require. `query` is evaluated with
 * `CSS.supports()` inside the engine under test.
 */
export const CSS_CAPABILITIES = Object.freeze({
    has: Object.freeze({
        query: 'selector(:has(*))',
        label: ':has() selector',
        minimums: 'Chromium 105, Safari 15.4, Firefox 121',
    }),
});

/**
 * Throws on a capability name the table does not define, so a typo in a
 * profile fails loudly instead of skipping the probe.
 * @param {readonly string[] | undefined} names
 * @returns {string[]}
 */
export function resolveCapabilityNames(names) {
    if (!Array.isArray(names) || names.length === 0) {
        throw new Error('A device profile must declare at least one cssCapabilities entry');
    }
    for (const name of names) {
        if (!Object.hasOwn(CSS_CAPABILITIES, name)) {
            throw new Error(`Unknown CSS capability '${name}'. Known: ${Object.keys(CSS_CAPABILITIES).join(', ')}`);
        }
    }
    return [...names];
}

/**
 * Evaluates each required capability in the page's engine.
 * @param {{ evaluate: (fn: Function, arg?: unknown) => Promise<unknown> }} page
 * @param {readonly string[]} names
 * @returns {Promise<Record<string, boolean>>}
 */
export async function probeCssCapabilities(page, names) {
    const resolved = resolveCapabilityNames(names);
    const queries = Object.fromEntries(resolved.map((name) => [name, CSS_CAPABILITIES[name].query]));
    const result = await page.evaluate((map) => Object.fromEntries(
        Object.entries(map).map(([name, query]) => [name, Boolean(globalThis.CSS?.supports?.(query))]),
    ), queries);
    return /** @type {Record<string, boolean>} */ (result);
}

/**
 * Turns a probe result into failure messages, one per missing capability.
 * @param {Record<string, boolean>} probe
 * @param {string} engine
 * @returns {string[]}
 */
export function cssCapabilityFailures(probe, engine) {
    return Object.entries(probe)
        .filter(([, supported]) => supported !== true)
        .map(([name]) => `${engine} lacks ${CSS_CAPABILITIES[name].label} (needs ${CSS_CAPABILITIES[name].minimums})`);
}
