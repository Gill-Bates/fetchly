//
// tools/ui-lint/lib/browser-contracts.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
//

// Page-level contract checks that need a real engine and the real DOM:
// main.js button wiring (DC-BTN-5, DC-DASH-2, DC-LIVE-3), dialog reuse on the
// vendored Bootstrap (DC-MODAL-5), focus indicators (DC-FOCUS-1/2), settings
// tab keys (DC-TAB-3) and forced colours (DC-MOTION-2). Each check returns
// `{ id, ok, detail }` records; none throws on a failed assertion.

import { contrastRatio, flattenColor, parseCssColor } from './contrast.mjs';

const WIRING_URL_A = 'https://www.youtube.com/watch?v=AAAAAAAAAAA';
const WIRING_URL_B = 'https://www.youtube.com/watch?v=BBBBBBBBBBB';
const WIRING_DEADLINE_MS = 8000;
const FOCUS_RING_MIN_CONTRAST = 3;
const SURFACE_TOKENS = ['--base', '--surface', '--surface-elevated'];

/** @returns {{ id: string, ok: boolean, detail: string }} */
export const record = (id, ok, detail = '') => ({ id, ok: Boolean(ok), detail });

/**
 * Holds every /api/info request until the check answers it, so the order of
 * the responses is under test control.
 * @param {import('playwright').Page} page
 */
async function installPreviewStubs(page) {
    const held = [];
    let submits = 0;
    await page.route('**/api/info?**', (route) => {
        held.push({ url: new URL(route.request().url()).searchParams.get('url'), route });
    });
    await page.route('**/api/thumbnail/resolve?**', (route) => route.fulfill({
        status: 200, contentType: 'application/json', body: JSON.stringify({ thumbnail_url: '' }),
    }));
    await page.route('https://img.youtube.com/**', (route) => route.abort());
    await page.route('**/api/submit', (route) => {
        submits += 1;
        return route.abort();
    });

    const waitHeld = async (url) => {
        const deadline = Date.now() + WIRING_DEADLINE_MS;
        while (Date.now() < deadline) {
            const entry = held.find((candidate) => candidate.url === url && !candidate.answered);
            if (entry) return entry;
            await page.waitForTimeout(25);
        }
        throw new Error(`no /api/info request held for ${url}`);
    };
    // A superseded request is aborted by the page, so answering it can throw.
    const answer = async (url, status, body) => {
        const entry = await waitHeld(url);
        entry.answered = true;
        await entry.route.fulfill({
            status, contentType: 'application/json', body: JSON.stringify(body),
        }).catch(() => { });
    };
    return { answer, waitHeld, submitCount: () => submits };
}

const submitState = (page) => page.evaluate(() => {
    const button = document.getElementById('submitBtn');
    const describedBy = button?.getAttribute('aria-describedby') ?? null;
    return {
        disabled: Boolean(button?.disabled),
        describedBy,
        targetExists: describedBy ? Boolean(document.getElementById(describedBy)) : null,
        summary: document.getElementById('metaSummary')?.textContent?.trim() ?? '',
    };
});

const waitForSubmitDisabled = (page, disabled) => page.waitForFunction(
    (expected) => document.getElementById('submitBtn')?.disabled === expected,
    disabled,
    { timeout: WIRING_DEADLINE_MS },
);

const PREVIEW_OK = { title: 'Fixture', formats: [], media_types: ['video', 'audio'], duration: 10 };

/**
 * main.js disabled-with-reason wiring against the real dashboard DOM.
 * @param {import('playwright').Page} page a page that has not loaded the dashboard yet
 * @param {string} baseUrl
 */
export async function checkPreviewWiring(page, baseUrl) {
    const out = [];
    const stubs = await installPreviewStubs(page);
    await page.goto(`${baseUrl}/`, { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#urlInput');

    // Rejected preview: disabled, reason referenced, enabled again on edit.
    await page.fill('#urlInput', WIRING_URL_A);
    await stubs.answer(WIRING_URL_A, 400, { detail: 'Fixture rejection reason' });
    await waitForSubmitDisabled(page, true);
    const blocked = await submitState(page);
    out.push(record('wiring.reject-disables', blocked.disabled, JSON.stringify(blocked.disabled)));
    out.push(record(
        'wiring.reject-describedby',
        blocked.describedBy === 'metaSummary' && blocked.targetExists === true && blocked.summary.length > 1,
        `aria-describedby=${blocked.describedBy} targetExists=${blocked.targetExists}`,
    ));

    // The submit handler must refuse as well, so Enter cannot bypass it.
    await page.evaluate(() => document.getElementById('submitBtn')?.form?.requestSubmit());
    await page.waitForTimeout(300);
    out.push(record('wiring.submit-refused-while-blocked', stubs.submitCount() === 0, `submit requests=${stubs.submitCount()}`));

    await page.fill('#urlInput', WIRING_URL_B);
    const edited = await submitState(page);
    out.push(record(
        'wiring.edit-reenables',
        !edited.disabled && edited.describedBy === null,
        `disabled=${edited.disabled} aria-describedby=${edited.describedBy}`,
    ));
    await stubs.answer(WIRING_URL_B, 200, PREVIEW_OK);

    // Stale guard: the superseded request is answered with a rejection after the
    // newer URL was requested and accepted.
    await page.fill('#urlInput', WIRING_URL_A);
    await stubs.waitHeld(WIRING_URL_A);
    await page.fill('#urlInput', WIRING_URL_B);
    await stubs.waitHeld(WIRING_URL_B);
    await stubs.answer(WIRING_URL_B, 200, PREVIEW_OK);
    await stubs.answer(WIRING_URL_A, 400, { detail: 'Stale rejection' });
    await page.waitForTimeout(400);
    const afterStale = await submitState(page);
    out.push(record(
        'wiring.stale-rejection-ignored',
        !afterStale.disabled && afterStale.describedBy === null,
        `disabled=${afterStale.disabled} aria-describedby=${afterStale.describedBy}`,
    ));

    // The mirror case: a late success for A must not unblock a rejected B.
    await page.fill('#urlInput', WIRING_URL_A);
    await stubs.waitHeld(WIRING_URL_A);
    await page.fill('#urlInput', WIRING_URL_B);
    await stubs.answer(WIRING_URL_B, 400, { detail: 'Fixture rejection for B' });
    await waitForSubmitDisabled(page, true);
    await stubs.answer(WIRING_URL_A, 200, PREVIEW_OK);
    await page.waitForTimeout(400);
    const afterLate = await submitState(page);
    out.push(record('wiring.late-success-keeps-block', afterLate.disabled && afterLate.describedBy === 'metaSummary', `disabled=${afterLate.disabled}`));
    return out;
}

/**
 * Dialog reuse on the real vendored Bootstrap: a reopen requested during the
 * hide transition (F10), and the cookie dialog clearing its paste (F06).
 * @param {import('playwright').Page} page a dashboard page with bootstrap loaded
 */
export async function checkModalTransitions(page) {
    const raw = await page.evaluate(async () => {
        const settle = (target, name) => new Promise((resolve) => target.addEventListener(name, resolve, { once: true }));
        const flag = (promise) => {
            const box = { done: false, value: undefined };
            promise.then((value) => { box.done = true; box.value = value; });
            return box;
        };
        const { confirmModal } = await import('/static/js/confirm.js');
        const { openCookiePasteDialog } = await import('/static/js/cookie-paste.js');
        const result = { bootstrapVersion: globalThis.bootstrap?.Modal?.VERSION ?? null };

        // Confirm: reopen during the hide transition.
        const first = flag(confirmModal({ title: 'First', message: 'one' }));
        const confirmRoot = document.getElementById('confirmModal');
        await settle(confirmRoot, 'shown.bs.modal');
        let second = null;
        confirmRoot.addEventListener('hide.bs.modal', () => {
            second = flag(confirmModal({ title: 'Second', message: 'two' }));
        }, { once: true });
        confirmRoot.querySelector('.btn-outline-secondary').click();
        await settle(confirmRoot, 'hidden.bs.modal');
        await settle(confirmRoot, 'shown.bs.modal');
        result.confirmReopen = {
            firstResolvedFalse: first.done && first.value === false,
            secondPending: second !== null && !second.done,
            visible: confirmRoot.classList.contains('show'),
            title: confirmRoot.querySelector('.modal-title').textContent,
        };
        confirmRoot.querySelector('.modal-footer .btn:not(.btn-outline-secondary)').click();
        await settle(confirmRoot, 'hidden.bs.modal');
        result.confirmReopen.secondConfirmed = second.done && second.value === true;

        // Confirm: second call while the first is still showing.
        const third = flag(confirmModal({ title: 'Third', message: 'three' }));
        const fourth = flag(confirmModal({ title: 'Fourth', message: 'four' }));
        await settle(confirmRoot, 'shown.bs.modal');
        result.confirmReplace = {
            thirdResolvedFalse: third.done && third.value === false,
            fourthPending: !fourth.done,
            title: confirmRoot.querySelector('.modal-title').textContent,
        };
        confirmRoot.querySelector('.btn-outline-secondary').click();
        await settle(confirmRoot, 'hidden.bs.modal');
        result.confirmReplace.fourthResolvedFalse = fourth.done && fourth.value === false;
        result.confirmClean = {
            backdrops: document.querySelectorAll('.modal-backdrop').length,
            bodyModalOpen: document.body.classList.contains('modal-open'),
        };

        // Cookie dialog: the paste is gone after close and after a reopen.
        const open = () => flag(openCookiePasteDialog({ platform: 'youtube', label: 'YouTube', onSubmit: async () => { } }));
        const cookieFirst = open();
        const cookieRoot = document.getElementById('cookiePasteModal');
        await settle(cookieRoot, 'shown.bs.modal');
        const textarea = cookieRoot.querySelector('textarea');
        textarea.value = 'fixture-paste-not-a-secret';
        textarea.dispatchEvent(new Event('input', { bubbles: true }));
        let cookieSecond = null;
        cookieRoot.addEventListener('hide.bs.modal', () => { cookieSecond = open(); }, { once: true });
        globalThis.bootstrap.Modal.getInstance(cookieRoot).hide();
        await settle(cookieRoot, 'hidden.bs.modal');
        await settle(cookieRoot, 'shown.bs.modal');
        result.cookieReopen = {
            firstResolvedFalse: cookieFirst.done && cookieFirst.value === false,
            secondPending: cookieSecond !== null && !cookieSecond.done,
            visible: cookieRoot.classList.contains('show'),
            pasteCleared: textarea.value === '',
        };
        textarea.value = 'fixture-paste-not-a-secret';
        globalThis.bootstrap.Modal.getInstance(cookieRoot).hide();
        await settle(cookieRoot, 'hidden.bs.modal');
        result.cookieClose = { pasteCleared: textarea.value === '', secondResolvedFalse: cookieSecond.done && cookieSecond.value === false };
        return result;
    });

    const { confirmReopen, confirmReplace, confirmClean, cookieReopen, cookieClose } = raw;
    return [
        record('modal.bootstrap-vendored', typeof raw.bootstrapVersion === 'string', `bootstrap ${raw.bootstrapVersion}`),
        record('modal.confirm-reopen-mid-transition', confirmReopen.firstResolvedFalse && confirmReopen.secondPending
            && confirmReopen.visible && confirmReopen.title === 'Second' && confirmReopen.secondConfirmed, JSON.stringify(confirmReopen)),
        record('modal.confirm-replace-while-showing', confirmReplace.thirdResolvedFalse && confirmReplace.fourthPending
            && confirmReplace.title === 'Fourth' && confirmReplace.fourthResolvedFalse, JSON.stringify(confirmReplace)),
        record('modal.confirm-leaves-no-backdrop', confirmClean.backdrops === 0 && !confirmClean.bodyModalOpen, JSON.stringify(confirmClean)),
        record('modal.cookie-reopen-mid-transition', cookieReopen.firstResolvedFalse && cookieReopen.secondPending
            && cookieReopen.visible && cookieReopen.pasteCleared, JSON.stringify(cookieReopen)),
        record('modal.cookie-paste-cleared-on-close', cookieClose.pasteCleared && cookieClose.secondResolvedFalse, JSON.stringify(cookieClose)),
    ];
}

/**
 * Presses Tab through the page and verifies each stop draws an indicator
 * (DC-FOCUS-1). Outside forced colours the outline must use `--focus-ring`.
 * @param {import('playwright').Page} page
 * @param {{ label: string, maxTabs: number, expectSkipLinkFirst?: boolean, forcedColors?: boolean }} options
 */
export async function checkKeyboardFocus(page, { label, maxTabs, expectSkipLinkFirst = true, forcedColors = false }) {
    await page.evaluate(() => { document.activeElement?.blur?.(); window.scrollTo(0, 0); });
    const ring = await page.evaluate(() => {
        if (!getComputedStyle(document.documentElement).getPropertyValue('--focus-ring').trim()) return null;
        const probe = document.createElement('i');
        probe.style.color = 'var(--focus-ring)';
        document.body.appendChild(probe);
        const value = getComputedStyle(probe).color;
        probe.remove();
        return value;
    });
    const stops = [];
    for (let index = 0; index < maxTabs; index += 1) {
        await page.keyboard.press('Tab');
        const stop = await page.evaluate(() => {
            const el = document.activeElement;
            if (!el || el === document.body) return null;
            const cs = getComputedStyle(el);
            return {
                label: `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ''}${el.className && typeof el.className === 'string' ? `.${el.className.trim().split(/\s+/)[0]}` : ''}`,
                skipLink: el.classList.contains('skip-link'),
                focusVisible: el.matches(':focus-visible'),
                outlineStyle: cs.outlineStyle,
                outlineWidth: Number.parseFloat(cs.outlineWidth) || 0,
                outlineColor: cs.outlineColor,
                boxShadow: cs.boxShadow,
            };
        });
        if (!stop) break;
        stops.push(stop);
    }
    const bad = stops.filter((stop) => {
        const outline = stop.outlineStyle !== 'none' && stop.outlineWidth >= 2;
        const shadow = !forcedColors && stop.boxShadow !== 'none';
        const colorOk = forcedColors || ring === null || !outline || stop.outlineColor === ring;
        return !stop.focusVisible || !(outline || shadow) || !colorOk;
    });
    const out = [
        record(`focus.${label}.reaches-controls`, stops.length >= 2, `${stops.length} stops`),
        record(`focus.${label}.focus-ring-token-defined`, ring !== null, ring === null ? '--focus-ring is undefined on this page (style.css not loaded?)' : ring),
        record(`focus.${label}.indicator-on-every-stop`, bad.length === 0, bad.length ? `missing: ${bad.map((stop) => `${stop.label} (outline ${stop.outlineStyle} ${stop.outlineWidth}px, shadow ${stop.boxShadow === 'none' ? 'none' : 'set'})`).join('; ')}` : `${stops.length} stops`),
    ];
    if (expectSkipLinkFirst) {
        out.push(record(`focus.${label}.skip-link-first`, stops[0]?.skipLink === true, stops[0]?.label ?? 'no stop'));
    }
    return out;
}

/**
 * WCAG ratio of `--focus-ring` against the page, card and elevated surfaces
 * (DC-FOCUS-2).
 * @param {import('playwright').Page} page
 */
export async function checkFocusRingContrast(page) {
    const defined = await page.evaluate(() => Boolean(getComputedStyle(document.documentElement).getPropertyValue('--focus-ring').trim()));
    if (!defined) return [record('focus.ring-contrast', false, '--focus-ring is undefined on this page, nothing to measure')];
    const colors = await page.evaluate((tokens) => {
        const read = (token) => {
            const probe = document.createElement('i');
            probe.style.color = `var(${token})`;
            document.body.appendChild(probe);
            const value = getComputedStyle(probe).color;
            probe.remove();
            return value;
        };
        return { ring: read('--focus-ring'), surfaces: Object.fromEntries(tokens.map((token) => [token, read(token)])) };
    }, SURFACE_TOKENS);
    const ring = parseCssColor(colors.ring);
    const base = parseCssColor(colors.surfaces['--base']);
    if (!ring || !base) return [record('focus.ring-contrast', false, `unparseable colours ${JSON.stringify(colors)}`)];
    const ratios = Object.entries(colors.surfaces).map(([token, value]) => {
        const surface = parseCssColor(value);
        const flat = surface ? flattenColor(surface, base) : null;
        return [token, flat ? contrastRatio(flattenColor(ring, flat), flat) : 0];
    });
    const worst = Math.min(...ratios.map(([, ratio]) => ratio));
    return [record(
        'focus.ring-contrast',
        worst >= FOCUS_RING_MIN_CONTRAST,
        ratios.map(([token, ratio]) => `${token}=${ratio.toFixed(2)}`).join(' '),
    )];
}

/**
 * Arrow keys move between Settings tabs with focus and selection in step
 * (DC-TAB-3).
 * @param {import('playwright').Page} page a settings page
 */
export async function checkSettingsTabKeys(page) {
    await page.focus('[role="tab"][aria-selected="true"]');
    const before = await page.evaluate(() => document.activeElement?.id ?? '');
    await page.keyboard.press('ArrowRight');
    await page.waitForTimeout(400);
    const after = await page.evaluate(() => {
        const el = document.activeElement;
        const panel = el?.getAttribute('aria-controls') ? document.getElementById(el.getAttribute('aria-controls')) : null;
        return {
            id: el?.id ?? '',
            role: el?.getAttribute('role'),
            selected: el?.getAttribute('aria-selected'),
            panelVisible: Boolean(panel && panel.classList.contains('active') && panel.getBoundingClientRect().height > 0),
        };
    });
    return [record(
        'tabs.arrow-key-moves-focus-and-selection',
        after.id !== '' && after.id !== before && after.role === 'tab' && after.selected === 'true' && after.panelVisible,
        JSON.stringify({ before, ...after }),
    )];
}

/**
 * Under forced colours the status carriers keep a border (DC-MOTION-2).
 * @param {import('playwright').Page} page
 * @returns {Promise<{ supported: boolean, records: ReturnType<typeof record>[] }>}
 */
export async function checkForcedColorsBorders(page, { requireCarrier = true } = {}) {
    const active = await page.evaluate(() => matchMedia('(forced-colors: active)').matches);
    if (!active) return { supported: false, records: [] };
    const rows = await page.evaluate(() => [...document.querySelectorAll('.status-pill, .ui-badge, .badge, .settings-update-badge')]
        .filter((el) => el.getBoundingClientRect().width > 0)
        .slice(0, 12)
        .map((el) => {
            const cs = getComputedStyle(el);
            return { label: `${el.tagName.toLowerCase()}.${el.classList[0]}`, style: cs.borderTopStyle, width: Number.parseFloat(cs.borderTopWidth) || 0 };
        }));
    const bare = rows.filter((row) => row.style === 'none' || row.width <= 0);
    return {
        supported: true,
        records: [record('forced-colors.status-carriers-bordered', (rows.length > 0 || !requireCarrier) && bare.length === 0,
            rows.length ? `${rows.length} checked, unbordered: ${bare.map((row) => row.label).join(', ') || 'none'}` : requireCarrier ? 'no status carrier rendered' : 'none rendered on this page')],
    };
}
