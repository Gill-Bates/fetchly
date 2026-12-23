//
// tools/ui-lint/run-browser-contracts.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

// Runs the browser contract checks per engine; a combination that cannot run
// is recorded as unsupported, never as passed.
import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

import { chromium, firefox, webkit } from 'playwright';

import {
    checkFocusRingContrast,
    checkForcedColorsBorders,
    checkKeyboardFocus,
    checkModalTransitions,
    checkPreviewWiring,
    checkSettingsTabKeys,
    record,
} from './lib/browser-contracts.mjs';
import { cssCapabilityFailures, probeCssCapabilities } from './lib/css-capabilities.mjs';
import { createContextOptions } from './run-ui-lint.mjs';

const LAUNCHERS = Object.freeze({ chromium, firefox, webkit });

/**
 * One row per engine and context. `device` names a DEVICE_PROFILES viewport;
 * the engine is chosen here because WebKit has no desktop profile.
 */
export const CONTRACT_MATRIX = Object.freeze([
    { name: 'chromium-desktop', engine: 'chromium', device: 'desktop', forcedColors: false },
    { name: 'firefox-desktop', engine: 'firefox', device: 'desktop-firefox', forcedColors: false },
    { name: 'webkit-desktop', engine: 'webkit', device: 'desktop', forcedColors: false },
    { name: 'webkit-iphone13', engine: 'webkit', device: 'mobile', forcedColors: false },
    { name: 'chromium-desktop-forced-colors', engine: 'chromium', device: 'desktop', forcedColors: true },
    { name: 'firefox-desktop-forced-colors', engine: 'firefox', device: 'desktop-firefox', forcedColors: true },
    { name: 'webkit-desktop-forced-colors', engine: 'webkit', device: 'desktop', forcedColors: true },
]);

/**
 * Runs the scenarios of one matrix row.
 * @param {import('playwright').Browser} browser
 * @param {typeof CONTRACT_MATRIX[number]} row
 * @param {{ baseUrl: string, loginBaseUrl: string, username?: string, password?: string, jobId?: string }} env
 */
export async function runMatrixRow(browser, row, env) {
    const results = [];
    const unsupported = [];
    const add = (pageName, records) => results.push(...records.map((entry) => ({ row: row.name, page: pageName, ...entry })));
    const scenario = async (pageName, context, fn) => {
        const page = await context.newPage();
        try {
            await fn(page);
        } catch (error) {
            add(pageName, [record('scenario.error', false, error instanceof Error ? error.message : String(error))]);
        } finally {
            await page.close().catch(() => { });
        }
    };

    const options = { ...createContextOptions(row.device), ...(row.forcedColors ? { forcedColors: 'active' } : {}) };
    // The login page redirects an authenticated visitor, so its checks get a context of their own.
    const loginContext = await browser.newContext(options);
    loginContext.setDefaultTimeout(10000);
    // One login serves every row: the login route allows 5 submits per minute.
    const context = await browser.newContext({ ...options, ...(env.session ? { storageState: env.session } : {}) });
    context.setDefaultTimeout(10000);
    try {
        const probeForced = async (page, pageName) => {
            const forced = await checkForcedColorsBorders(page, { requireCarrier: pageName !== 'login' });
            if (!forced.supported) {
                unsupported.push({ row: row.name, page: pageName, reason: `${row.engine} does not report forced-colors: active under Playwright emulation` });
            }
            add(pageName, forced.records);
            return forced.supported;
        };
        const focus = (page, pageName, maxTabs, extra = {}) => checkKeyboardFocus(
            page,
            { label: pageName, maxTabs, forcedColors: row.forcedColors, ...extra },
        );

        await scenario('login', loginContext, async (page) => {
            await page.goto(`${env.loginBaseUrl}/login`, { waitUntil: 'domcontentloaded' });
            await page.waitForSelector('#login-form');
            add('login', cssCapabilityFailures(await probeCssCapabilities(page, ['has']), row.engine)
                .map((detail) => record('capabilities.has', false, detail)));
            if (!row.forcedColors) {
                add('login', await checkFocusRingContrast(page));
            } else if (!await probeForced(page, 'login')) return;
            add('login', await focus(page, 'login', 4));
        });

        await scenario('login', context, async (page) => {
            if (!env.username || !env.password) {
                unsupported.push({ row: row.name, page: 'login-submit', reason: 'no credentials given; the app under test has authentication off' });
                return;
            }
            if (env.session) return;
            await page.goto(`${env.baseUrl}/login`, { waitUntil: 'domcontentloaded' });
            // The login form rejects a submit younger than one second (honeypot time trap).
            await page.waitForTimeout(1500);
            await page.fill('#username', env.username);
            await page.fill('#password', env.password);
            await Promise.all([
                page.waitForURL((url) => !url.pathname.startsWith('/login'), { timeout: 10000 }),
                page.click('#submit-btn'),
            ]);
            env.session = await context.storageState();
        });

        if (!row.forcedColors) {
            await scenario('dashboard', context, async (page) => {
                add('dashboard', await checkPreviewWiring(page, env.baseUrl));
            });
        }
        await scenario('dashboard', context, async (page) => {
            await page.goto(`${env.baseUrl}/`, { waitUntil: 'domcontentloaded' });
            await page.waitForSelector('#urlInput');
            if (!row.forcedColors) add('dashboard', await checkModalTransitions(page));
            else await probeForced(page, 'dashboard');
            add('dashboard', await focus(page, 'dashboard', 12));
        });
        await scenario('settings', context, async (page) => {
            await page.goto(`${env.baseUrl}/settings`, { waitUntil: 'domcontentloaded' });
            await page.waitForSelector('[role="tab"][aria-selected="true"]');
            // Focus first: the arrow-key check moves the sequential focus start point.
            if (row.forcedColors) await probeForced(page, 'settings');
            add('settings', await focus(page, 'settings', 10));
            if (!row.forcedColors) add('settings', await checkSettingsTabKeys(page));
        });
        if (env.jobId) {
            await scenario('job', context, async (page) => {
                await page.goto(`${env.baseUrl}/job/${env.jobId}`, { waitUntil: 'domcontentloaded' });
                await page.waitForSelector('#status');
                if (row.forcedColors) await probeForced(page, 'job');
                add('job', await focus(page, 'job', 12));
            });
        } else {
            unsupported.push({ row: row.name, page: 'job', reason: 'UI_LINT_JOB_ID not set' });
        }
    } finally {
        await context.close();
        await loginContext.close();
    }
    return { results, unsupported };
}

async function main() {
    const env = {
        baseUrl: process.env.UI_LINT_BASE_URL || 'http://127.0.0.1:8000',
        username: process.env.UI_LINT_USERNAME,
        password: process.env.UI_LINT_PASSWORD,
        jobId: process.env.UI_LINT_JOB_ID,
    };
    env.loginBaseUrl = process.env.UI_LINT_LOGIN_BASE_URL || env.baseUrl;
    const outputDir = process.env.UI_LINT_OUTPUT_DIR || `/tmp/fetchly-browser-contracts-${Date.now()}`;
    const engines = (process.env.UI_LINT_BROWSERS || Object.keys(LAUNCHERS).join(','))
        .split(',').map((name) => name.trim()).filter(Boolean);
    const browsers = new Map();
    const launchErrors = [];
    for (const engine of engines) {
        try {
            browsers.set(engine, await LAUNCHERS[engine].launch({ headless: true }));
        } catch (error) {
            launchErrors.push({ engine, reason: error instanceof Error ? error.message.split('\n')[0] : String(error) });
        }
    }

    const all = [];
    const unsupported = [];
    try {
        for (const row of CONTRACT_MATRIX.filter((entry) => engines.includes(entry.engine))) {
            const browser = browsers.get(row.engine);
            if (!browser) {
                unsupported.push({ row: row.name, page: '*', reason: `${row.engine} failed to launch` });
                continue;
            }
            const outcome = await runMatrixRow(browser, row, env);
            all.push(...outcome.results);
            unsupported.push(...outcome.unsupported);
            const failed = outcome.results.filter((entry) => !entry.ok);
            console.log(`${failed.length ? 'FAIL' : 'PASS'} ${row.name}: ${outcome.results.length} checks, ${failed.length} failed`);
            for (const entry of failed) console.log(`  - ${entry.page} ${entry.id}: ${entry.detail}`);
        }
    } finally {
        await Promise.all([...browsers.values()].map((browser) => browser.close().catch(() => { })));
    }

    await mkdir(outputDir, { recursive: true });
    const resultsPath = path.join(outputDir, 'browser-contracts.json');
    await writeFile(resultsPath, `${JSON.stringify({ results: all, unsupported, launchErrors }, null, 2)}\n`);
    for (const entry of unsupported) console.log(`UNSUPPORTED ${entry.row} ${entry.page}: ${entry.reason}`);
    for (const entry of launchErrors) console.log(`Engine unavailable: ${entry.engine} (${entry.reason})`);
    console.log(`Results JSON: ${resultsPath}`);
    process.exitCode = all.some((entry) => !entry.ok) || launchErrors.length > 0 ? 1 : 0;
}

const invokedDirectly = process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href;
if (invokedDirectly) {
    main().catch((error) => {
        console.error(error instanceof Error ? error.stack || error.message : String(error));
        process.exit(1);
    });
}
