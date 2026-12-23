//
// tools/ui-lint/lib/source-contracts.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

// Source-level contract checks for the jobs list and the settings page.
//
// These rules are the odd ones out in the audit: they never touch a page.
// They read app/static/js/*.js, app/templates/settings.html and
// app/static/style.css and assert that a handful of invariants are still
// spelled out in the source - the paging offset stays monotonic, infinite
// scroll stays bound to the local scroller, the mobile job row keeps the
// shared Download/Share menu, settings hints stay the icon component.
//
// They lived inside run-ui-lint.mjs, which meant they only ran behind a
// Playwright launch, a logged-in session and a seeded database. That is a lot
// of moving parts for a regex, and it kept them out of CI entirely. Extracted
// here they have no dependency beyond node:fs, so the same checks run as a
// plain lint step (see ../check-source-contracts.mjs) and still feed the
// per-view metrics of the full audit.
//
// Nothing in this file may import playwright, or the CI lint step needs the
// ui-lint sub-project installed again.
//
import { readdir, readFile } from 'node:fs/promises';
import { sep } from 'node:path';

const MAIN_JS_PATH = new URL('../../../app/static/js/main.js', import.meta.url);
const JOBS_JS_PATH = new URL('../../../app/static/js/jobs.js', import.meta.url);
const UI_JS_PATH = new URL('../../../app/static/js/ui.js', import.meta.url);
const SETTINGS_JS_PATH = new URL('../../../app/static/js/settings.js', import.meta.url);
const SETTINGS_TEMPLATE_PATH = new URL('../../../app/templates/settings.html', import.meta.url);
const SETTINGS_STYLE_PATH = new URL('../../../app/static/style.css', import.meta.url);
const TEMPLATE_DIR_PATH = new URL('../../../app/templates/', import.meta.url);
const SCRIPT_DIR_PATH = new URL('../../../app/static/js/', import.meta.url);

/** Metric keys produced by the jobs-list contracts, in report order. */
export const JOBS_SOURCE_CONTRACT_KEYS = Object.freeze([
    'jobsInfiniteScrollNotObserverBased',
    'jobsPagingOffsetContractBroken',
    'jobsDesktopFileSizePlacementBroken',
    'jobsMobileShareActionMissing',
]);

/** Metric keys produced by the static-asset contracts, in report order. */
export const ASSET_SOURCE_CONTRACT_KEYS = Object.freeze([
    'templateAssetVersionHandwritten',
]);

/** Metric keys produced by the script/markup wiring contracts, in report order. */
export const SCRIPT_SOURCE_CONTRACT_KEYS = Object.freeze([
    'scriptElementIdMissingFromMarkup',
]);

/** Metric keys produced by the settings contracts, in report order. */
export const SETTINGS_SOURCE_CONTRACT_KEYS = Object.freeze([
    'settingsSaveToastContractBroken',
    'settingsHintContractBroken',
    'settingsHintSpacingContractBroken',
    'settingsStatusReadsUnversioned',
]);

export const SOURCE_CONTRACT_KEYS = Object.freeze([
    ...JOBS_SOURCE_CONTRACT_KEYS,
    ...SETTINGS_SOURCE_CONTRACT_KEYS,
    ...ASSET_SOURCE_CONTRACT_KEYS,
    ...SCRIPT_SOURCE_CONTRACT_KEYS,
]);

/**
 * The single wording for every contract, shared by the browser runner's
 * per-view failure list and the standalone lint step. Two copies would drift
 * and a reader would not know which one the CI log came from.
 */
export const SOURCE_CONTRACT_MESSAGES = Object.freeze({
    jobsInfiniteScrollNotObserverBased: 'jobs infinite scroll is not driven by an IntersectionObserver rooted at the local scroller',
    jobsPagingOffsetContractBroken: 'jobs pagination offset is not monotonic across row trimming',
    jobsDesktopFileSizePlacementBroken: 'desktop job file size must share the Media metadata line and stay out of Status',
    jobsMobileShareActionMissing: 'mobile downloadable jobs must expose the same Share/Details dropdown menu as desktop',
    settingsSaveToastContractBroken: 'settings autosave must stay quiet, while errors use toasts and no inline save-status row is rendered',
    settingsHintContractBroken: 'settings explanation hints must use the info-icon hint style',
    settingsHintSpacingContractBroken: 'settings explanation hints must share the global 4px spacing rule',
    settingsStatusReadsUnversioned: 'settings status reads must be generation-guarded, and logo writes serialised, so a slow read cannot repaint a newer state',
    templateAssetVersionHandwritten: 'templates must address /static through asset_url(), never a hand-written ?v= token',
    scriptElementIdMissingFromMarkup: 'every getElementById() id must be rendered by a template or assigned by the scripts themselves',
});

/**
 * Repo-relative files each contract reads, so a failure can point at
 * something. The regexes span whole files, so there is no line to give.
 */
export const SOURCE_CONTRACT_FILES = Object.freeze({
    jobsInfiniteScrollNotObserverBased: Object.freeze(['app/static/js/main.js']),
    jobsPagingOffsetContractBroken: Object.freeze(['app/static/js/jobs.js']),
    jobsDesktopFileSizePlacementBroken: Object.freeze(['app/static/js/jobs.js']),
    jobsMobileShareActionMissing: Object.freeze(['app/static/js/ui.js']),
    settingsSaveToastContractBroken: Object.freeze(['app/static/js/settings.js', 'app/templates/settings.html']),
    settingsHintContractBroken: Object.freeze(['app/templates/settings.html', 'app/static/style.css']),
    settingsHintSpacingContractBroken: Object.freeze(['app/static/style.css']),
    settingsStatusReadsUnversioned: Object.freeze(['app/static/js/settings.js']),
    // Filled in by the asset contract with the templates that actually
    // carry a token, so the CI annotation lands on the file to fix.
    templateAssetVersionHandwritten: () => assetContractOffenders,
    // Same discovery as the asset contract: the offending module is
    // whichever script asked for an id nothing renders.
    scriptElementIdMissingFromMarkup: () => scriptContractOffenders,
});


// A regex literal may follow only these, which keeps `a / b` out of it.
const REGEX_PRECEDERS = new Set(['', '(', ',', '=', ':', '[', '!', '&', '|', '?', '{', '}', ';', '+', '-', '*', '%', '<', '>', '~', '^']);

/** End index (exclusive) of the string, template or regex literal starting at `i`, or `i`. */
function literalEnd(source, i, previous) {
    const quote = source[i];
    const single = quote === '"' || quote === "'";
    const regex = quote === '/' && REGEX_PRECEDERS.has(previous) && !'/*'.includes(source[i + 1] ?? '');
    if (!single && !regex && quote !== '`') return i;
    let inClass = false;
    for (let j = i + 1; j < source.length; j += 1) {
        const ch = source[j];
        if (ch === '\\') { j += 1; continue; }
        if ((single || regex) && ch === '\n') return j;
        if (regex && ch === '[') inClass = true;
        else if (regex && ch === ']') inClass = false;
        else if (ch === quote && !inClass) return j + 1;
    }
    return source.length;
}

/** Blanks JS comments (newlines kept) and leaves strings, templates and regexes alone. */
function stripJsComments(source) {
    let out = '';
    let previous = '';
    for (let i = 0; i < source.length;) {
        const pair = source.slice(i, i + 2);
        if (pair === '//' || pair === '/*') {
            const end = pair === '//'
                ? (source.indexOf('\n', i) === -1 ? source.length : source.indexOf('\n', i))
                : (source.indexOf('*/', i + 2) === -1 ? source.length : source.indexOf('*/', i + 2) + 2);
            out += source.slice(i, end).replace(/[^\n]/g, ' ');
            i = end;
            continue;
        }
        const end = literalEnd(source, i, previous);
        if (end > i) {
            out += source.slice(i, end);
            previous = 'x';
            i = end;
            continue;
        }
        out += source[i];
        if (!/\s/.test(source[i])) previous = source[i];
        i += 1;
    }
    return out;
}

/** Index just past the bracket that closes the one at `openIndex`; -1 if unbalanced. */
function closingIndex(source, openIndex, open, close) {
    let depth = 0;
    let previous = '';
    for (let i = openIndex; i < source.length;) {
        const end = literalEnd(source, i, previous);
        if (end > i) { previous = 'x'; i = end; continue; }
        if (source[i] === open) depth += 1;
        else if (source[i] === close) {
            depth -= 1;
            if (depth === 0) return i + 1;
        }
        if (!/\s/.test(source[i])) previous = source[i];
        i += 1;
    }
    return -1;
}

/** Inner text of the `{}` block opened by the first match of `opener` in `text`, or null. */
function blockAfter(text, opener) {
    const match = opener.exec(text);
    if (!match) return null;
    const open = match.index + match[0].length - 1;
    const end = closingIndex(text, open, '{', '}');
    return end === -1 ? null : text.slice(open + 1, end - 1);
}

/** Comment-free body of `function name(...) { ... }`, or '' when it is not found. */
function functionBody(source, name) {
    const clean = stripJsComments(source);
    return blockAfter(clean, new RegExp(`function\\s+${name}\\s*\\([^]*?\\)\\s*\\{`)) ?? '';
}

/**
 * Every contract reported as satisfied. Views that do not render the jobs list
 * or the settings form spread these in so the metric shape stays uniform.
 * @param {readonly string[]} keys
 * @returns {Readonly<Record<string, false>>}
 */
function passing(keys) {
    return Object.freeze(Object.fromEntries(keys.map((key) => [key, false])));
}

export const JOBS_SOURCE_CONTRACT_DEFAULTS = passing(JOBS_SOURCE_CONTRACT_KEYS);
export const SETTINGS_SOURCE_CONTRACT_DEFAULTS = passing(SETTINGS_SOURCE_CONTRACT_KEYS);

/** Sorted names keep offender lists reproducible; readdir order is not guaranteed. */
async function readAll(dir, extension) {
    const names = (await readdir(dir, { recursive: true }))
        .filter((name) => name.endsWith(extension))
        .sort();
    return Promise.all(names.map(async (name) => ({
        name: name.split(sep).join('/'),
        source: await readFile(new URL(name, dir), 'utf8'),
    })));
}

let templateSourcesPromise;
let scriptSourcesPromise;
const templateSources = () => (templateSourcesPromise ??= readAll(TEMPLATE_DIR_PATH, '.html'));
const scriptSources = () => (scriptSourcesPromise ??= readAll(SCRIPT_DIR_PATH, '.js'));

let jobsSourceContractMetricsPromise;
let settingsSourceContractMetricsPromise;
let assetSourceContractMetricsPromise;
let assetContractOffenders = Object.freeze([]);
let scriptSourceContractMetricsPromise;
let scriptContractOffenders = Object.freeze([]);

/**
 * @param {string} jobsJsSource app/static/js/jobs.js
 * @returns {boolean} true when the pagination offset contract is broken
 */
export function pagingOffsetContractBroken(jobsJsSource) {
    const seed = /state\.nextOffset\s*=\s*state\.jobs\.length/g;
    const clean = stripJsComments(jobsJsSource);
    const initBody = functionBody(jobsJsSource, 'init');
    // The seed must be the only one, sit in init(), and land between the
    // bootstrap fill and the trim so the first page starts past the rows.
    const replaceAt = initBody.search(/\breplaceJobs\(/);
    const seedAt = initBody.search(seed);
    const trimAt = initBody.search(/\btrimJobs\(/);
    const seedsOnceInOrder = (clean.match(seed) || []).length === 1
        && (initBody.match(seed) || []).length === 1
        && replaceAt !== -1 && replaceAt < seedAt && seedAt < trimAt;
    const usesLegacyDomSyncHelper = /function\s+syncNextOffset\s*\(/.test(jobsJsSource)
        || /\bsyncNextOffset\(\)/.test(jobsJsSource);

    const tracksMonotonicOffset = /nextOffset:\s*0/.test(jobsJsSource)
        && /const currentOffset = state\.nextOffset/.test(jobsJsSource)
        && /await fetchFn\(currentOffset\)/.test(jobsJsSource)
        && /state\.nextOffset\s*=\s*currentOffset\s*\+\s*jobs\.length/.test(jobsJsSource);
    const usesRenderedCountAsFetchOffset = /fetchFn\(\s*(?:getRenderedJobCount\(|tbody\s*\.\s*querySelectorAll\(|document\s*\.\s*querySelectorAll\()[\s\S]*?\)/.test(jobsJsSource);

    return !tracksMonotonicOffset || usesRenderedCountAsFetchOffset || usesLegacyDomSyncHelper || !seedsOnceInOrder;
}

export async function getJobsSourceContractMetrics() {
    if (!jobsSourceContractMetricsPromise) {
        jobsSourceContractMetricsPromise = (async () => {
            const [mainJsSource, jobsJsSource, uiJsSource] = await Promise.all([
                readFile(MAIN_JS_PATH, 'utf8'),
                readFile(JOBS_JS_PATH, 'utf8'),
                readFile(UI_JS_PATH, 'utf8'),
            ]);

            const observerBoundToScroller = /new IntersectionObserver\([\s\S]*?root:\s*jobsScrollContainer[\s\S]*?observer\.observe\(jobsSentinel\)/.test(mainJsSource);
            const localScrollFallback = /jobsScrollContainer\.addEventListener\(\s*['"]scroll['"]\s*,\s*onScroll/.test(mainJsSource);
            const windowScrollLoadsMore = /window\.addEventListener\(\s*['"]scroll['"][\s\S]{0,400}?maybeLoadMoreJobs/.test(mainJsSource);

            const pagingOffsetBroken = pagingOffsetContractBroken(jobsJsSource);

            const desktopMediaSecondarySource = jobsJsSource.match(
                /function formatDesktopMediaSecondary\(job\)\s*\{([\s\S]*?)\n\}/,
            )?.[1] || '';
            const desktopMediaDetailUsesSharedText = (
                /humanSize\(job\?\.filesize_bytes\)/.test(desktopMediaSecondarySource)
                && /mediaDetail\.className\s*=\s*["']meta-sub job-media-detail["'];[\s\S]{0,200}?mediaDetail\.textContent\s*=\s*formatDesktopMediaSecondary\(job\)/.test(jobsJsSource)
            );
            const desktopStatusWithoutSizeCalls = [
                ...jobsJsSource.matchAll(/renderJobStatus\(job,\s*\{\s*showSize:\s*false\s*\}\)/g),
            ].length;
            const mobileDownloadActionSource = uiJsSource.match(
                /function createMobileDownloadAction\(job\)\s*\{([\s\S]*?)\n\}/,
            )?.[1] || '';
            const mobileSharesDesktopDownloadMenu = (
                /createDownloadOptionsMenu\(job\)/.test(mobileDownloadActionSource)
                && /function createDownloadOptionsMenu\(job\)[\s\S]*?["']share["'][\s\S]*?action:\s*["']share-job["']/.test(uiJsSource)
                && /return createMobileDownloadAction\(action\.job\)/.test(uiJsSource)
            );

            return {
                jobsInfiniteScrollNotObserverBased: !(observerBoundToScroller && localScrollFallback) || windowScrollLoadsMore,
                jobsPagingOffsetContractBroken: pagingOffsetBroken,
                jobsDesktopFileSizePlacementBroken: !desktopMediaDetailUsesSharedText
                    || desktopStatusWithoutSizeCalls < 2,
                jobsMobileShareActionMissing: !mobileSharesDesktopDownloadMenu,
            };
        })();
    }

    return jobsSourceContractMetricsPromise;
}

/**
 * @param {string} settingsJsSource app/static/js/settings.js
 * @returns {boolean} true when a status read or logo write contract is broken
 */
export function settingsStatusReadsUnversioned(settingsJsSource) {
    // A stale status read must not repaint over a newer state, so each read drops its result
    // once a mutation bumped its generation. settings.js touches the DOM at import time.
    const REPAINT = /\b(?:set|render)[A-Z]\w*\(/;
    const versionedRead = (fn, counter) => {
        const body = functionBody(settingsJsSource, fn);
        const guard = new RegExp(`if\\s*\\(\\s*generation\\s*!==\\s*${counter}\\s*\\)\\s*return\\b`, 'g');
        const catchAt = body.search(/\}\s*catch\b/);
        const tried = catchAt === -1 ? body : body.slice(0, catchAt);
        const caught = catchAt === -1 ? '' : (blockAfter(body.slice(catchAt), /\bcatch\s*(?:\([^)]*\))?\s*\{/) ?? '');
        const awaits = (tried.match(/\bawait\b/g) || []).length;
        const guards = [...tried.matchAll(guard)];
        const firstRepaint = tried.search(REPAINT);
        return new RegExp(`const generation = \\+\\+${counter}`).test(body)
            && guards.length >= Math.max(awaits, 1)
            && (firstRepaint === -1 || guards[0].index < firstRepaint)
            && (!REPAINT.test(caught) || guard.test(caught));
    };
    const statusReadsVersioned = (
        versionedRead('loadLalalStatus', 'lalalStatusGeneration')
        && versionedRead('loadLogoStatus', 'logoStatusGeneration')
        && versionedRead('loadCookieStatuses', 'cookieStatusGeneration')
    );
    // A logo write takes the busy flag before its try block, re-checks it
    // after every await that precedes the claim, and releases it in finally.
    const serialisedLogoWrite = (fn) => {
        const body = functionBody(settingsJsSource, fn);
        const claims = [...body.matchAll(/\bisLogoBusy = true;/g)];
        const claimAt = claims[0]?.index ?? -1;
        const checkBusy = /if\s*\([^)]*\bisLogoBusy\b[^)]*\)\s*return\b/;
        const beforeClaim = body.slice(0, Math.max(claimAt, 0));
        const lastAwait = beforeClaim.lastIndexOf('await ');
        return claims.length === 1
            && claimAt < body.search(/\btry\s*\{/)
            && checkBusy.test(beforeClaim)
            && (lastAwait === -1 || checkBusy.test(beforeClaim.slice(lastAwait)))
            && /\bisLogoBusy = false;/.test(blockAfter(body, /\bfinally\s*\{/) ?? '')
            && /\blogoStatusGeneration \+= 1\b/.test(body);
    };
    // The other mutations must invalidate their reads as well.
    const mutationsInvalidateReads = (
        /lalalStatusGeneration \+= 1/.test(settingsJsSource)
        && (settingsJsSource.match(/cookieStatusGeneration \+= 1/g) || []).length >= 2
    );
    return !statusReadsVersioned
        || !mutationsInvalidateReads
        || !serialisedLogoWrite('uploadLogo')
        || !serialisedLogoWrite('removeLogo');
}

/**
 * Declarations of the one rule whose selector is exactly `selector`, or null
 * unless there is exactly one. Comments are stripped first.
 * @param {string} css
 * @param {string} selector
 * @returns {string | null}
 */
function ruleDeclarations(css, selector) {
    const rules = [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)]
        .filter(([, rule]) => rule.trim().replace(/\s+/g, ' ') === selector);
    return rules.length === 1 ? rules[0][2] : null;
}

/**
 * @param {string} css app/static/style.css
 * @returns {boolean} true when the hint colour or icon layout is broken
 */
export function hintStyleContractBroken(css) {
    const hint = ruleDeclarations(css, '.app-root--settings .setting-hint');
    const withIcon = ruleDeclarations(css, '.app-root--settings .setting-hint--with-icon');
    return !/--text-hint\s*:/.test(css.replace(/\/\*[\s\S]*?\*\//g, ''))
        || hint === null
        || !/(?:^|[;\s])color\s*:\s*var\(--text-hint\)/.test(hint)
        || withIcon === null
        || !/(?:^|[;\s])display\s*:\s*inline-flex\b/.test(withIcon);
}

/**
 * The contract is the global spacing token at its 4px value, so the hint
 * must use var(--space-1) and :root must still define it as 4px.
 * @param {string} css app/static/style.css
 * @returns {boolean} true when the hint spacing contract is broken
 */
export function hintSpacingContractBroken(css) {
    const hint = ruleDeclarations(css, '.app-root--settings .setting-hint');
    const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
    const rootDeclarations = [...stripped.matchAll(/(?:^|\})\s*:root\s*\{([^{}]*)\}/g)].map((match) => match[1]).join(';');
    const hintMargins = [...stripped.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(
        ([, selector, declarations]) => /(^|[\s>+~,])\.setting-hint(?![-\w])/.test(selector)
            && /margin-top\s*:/.test(declarations),
    );
    return hint === null
        || hintMargins.length !== 1
        || !/(?:^|[;\s])margin-top\s*:\s*var\(--space-1\)\s*(?:;|$)/.test(hint)
        || !/(?:^|[;\s])--space-1\s*:\s*4px\s*(?:;|$)/.test(rootDeclarations);
}

/**
 * Only a ?v= / &v= token counts; direct unversioned /static references are
 * allowed on purpose (font preloads must match the @font-face URL, images).
 * @param {string} source template source
 * @returns {boolean}
 */
export function hasHandwrittenAssetVersion(source) {
    return /["'(]\/static\/[^"')\s]*[?&](?:amp;)?v=/.test(source);
}

export async function getSettingsSourceContractMetrics() {
    if (!settingsSourceContractMetricsPromise) {
        settingsSourceContractMetricsPromise = (async () => {
            const [settingsJsSource, settingsTemplateSource, settingsStyleSource] = await Promise.all([
                readFile(SETTINGS_JS_PATH, 'utf8'),
                readFile(SETTINGS_TEMPLATE_PATH, 'utf8'),
                readFile(SETTINGS_STYLE_PATH, 'utf8'),
            ]);

            const validationUsesToast = /showToast\(\s*validation\.error\s*,\s*["']danger["']\s*\)/.test(settingsJsSource);
            const autosaveSuccessToast = /showToast\(\s*payload\.message\s*\|\|\s*["']Settings updated["']\s*,\s*["']success["']\s*\)/.test(settingsJsSource);
            const jsUsesInlineSaveStatus = /\b(?:AUTO_SAVE_STATE|setAutoSaveState|autoSaveIndicator|settingsSaveBtn|settingsAlert)\b/.test(settingsJsSource);
            const templateHasInlineSaveStatus = /(?:id=["'](?:autoSaveIndicator|settingsSaveBtn|settingsAlert)["']|class=["'][^"']*settings-status-bar)/.test(settingsTemplateSource);

            const hints = [...settingsTemplateSource.matchAll(
                /<(small|p)\b[^>]*\bclass=["'][^"']*\bsetting-hint\b[^"']*["'][^>]*>([\s\S]*?)<\/\1>/g,
            )];
            // The contract is the *component*: every hint is the icon variant
            // and leads with a setting-hint-icon span. The glyph is not part
            // of it - a hint that explains a forced setting says `lock` and
            // one that warns about a cost says `warning`, and demanding
            // `info` everywhere would make those hints worse to satisfy the
            // lint rather than the other way round. The allowlist keeps the
            // set deliberate without pinning it to one icon.
            const HINT_ICONS = ['info', 'lock', 'warning'];
            const hintIconPattern = new RegExp(
                `^\\s*<span\\b[^>]*\\bclass=["'][^"']*\\bmaterial-symbols-outlined\\b[^"']*\\bsetting-hint-icon\\b[^"']*["'][^>]*>\\s*(?:${HINT_ICONS.join('|')})\\s*<\\/span>`,
            );
            const hintContractBroken = hints.length === 0 || hints.some((hint) => {
                const openingTag = hint[0].slice(0, hint[0].indexOf('>') + 1);
                const content = hint[2];
                return !openingTag.includes('setting-hint--with-icon')
                    || !hintIconPattern.test(content);
            });
            const statusReadsUnversioned = settingsStatusReadsUnversioned(settingsJsSource);
            return {
                settingsSaveToastContractBroken: !validationUsesToast
                    || autosaveSuccessToast
                    || jsUsesInlineSaveStatus
                    || templateHasInlineSaveStatus,
                settingsHintContractBroken: hintContractBroken || hintStyleContractBroken(settingsStyleSource),
                settingsHintSpacingContractBroken: hintSpacingContractBroken(settingsStyleSource),
                settingsStatusReadsUnversioned: statusReadsUnversioned,
            };
        })();
    }

    return settingsSourceContractMetricsPromise;
}

/**
 * Cache busting for /static is derived, not typed: app/utils/assets.py hashes
 * the file and Jinja's asset_url() puts that hash in the URL. A hand-written
 * `?v=20260903d` looks like the same thing and is not - it only changes when
 * someone remembers to change it, and a forgotten bump serves the browser an
 * old stylesheet against new markup. That is not hypothetical: the phone
 * caption on the stat tiles shipped against a cached style.css and rendered in
 * the number's own font, because the rule that sizes it never reached iOS.
 *
 * ESLint carries the same rule for the `import "./x.js?v=..."` specifiers
 * (see tools/eslint.config.mjs); it cannot parse Jinja, so the templates are
 * checked here.
 */
export async function getAssetSourceContractMetrics() {
    if (!assetSourceContractMetricsPromise) {
        assetSourceContractMetricsPromise = (async () => {
            const offenders = (await templateSources())
                .filter(({ source }) => hasHandwrittenAssetVersion(source))
                .map(({ name }) => name);
            assetContractOffenders = Object.freeze(
                offenders.map((name) => `app/templates/${name}`),
            );

            return { templateAssetVersionHandwritten: offenders.length > 0 };
        })();
    }

    return assetSourceContractMetricsPromise;
}

/**
 * Literal ids the templates render. An id with Jinja in it (`id="{{ job.id }}"`)
 * is row data no script can name, so it stays out: admitting it would let a
 * real typo hide behind it.
 * @param {readonly string[]} sources template sources
 * @returns {Set<string>}
 */
export function markupElementIds(sources) {
    const ids = new Set();
    for (const source of sources) {
        const withoutComments = source.replace(/\{#[\s\S]*?#\}/g, '').replace(/<!--[\s\S]*?-->/g, '');
        // Quote-aware, so a `>` inside an attribute value does not end the tag.
        for (const tag of withoutComments.matchAll(/<[A-Za-z](?:"[^"]*"|'[^']*'|[^>"'])*>/g)) {
            const id = tag[0].match(/\s+id\s*=\s*(["'])(.*?)\1/);
            if (id && !/\{[{%#]/.test(id[2])) {
                ids.add(id[2]);
            }
        }
    }
    return ids;
}

/** Ids a script creates itself: builder options, `.id =` and markup in a string. */
function scriptAssignedIds(source) {
    const ids = new Set();
    const patterns = [
        // A bare `{ id: ... }` is data, so only the known DOM builders count.
        /\bbuild(?:Mobile|Desktop)EmptyState\s*\([^;{}]*\{[^{}]*?\bid\s*:\s*["'`]([^"'`]+)["'`]/g,
        /\.id\s*=\s*["'`]([^"'`]+)["'`]/g,
        /\bid=\\?["']([^"'\\]+)\\?["']/g,
    ];
    const code = stripJsComments(source);
    for (const pattern of patterns) {
        for (const match of code.matchAll(pattern)) {
            ids.add(match[1]);
        }
    }
    return ids;
}

/**
 * Literal `getElementById()` ids that neither a template nor any script
 * provides. A miss is silent at runtime - the lookup returns null and every
 * later `el?.` does nothing - so a typo has to be caught here. Computed lookups
 * are out of scope.
 * @param {readonly { name: string, source: string }[]} scripts
 * @param {ReadonlySet<string>} markupIds
 * @returns {{ name: string, ids: string[] }[]}
 */
export function unresolvedElementIds(scripts, markupIds) {
    const known = new Set(markupIds);
    for (const { source } of scripts) {
        for (const id of scriptAssignedIds(source)) {
            known.add(id);
        }
    }

    const offenders = [];
    for (const { name, source } of scripts) {
        const missing = new Set();
        for (const match of stripJsComments(source).matchAll(/getElementById\(\s*(["'`])([^"'`]+)\1\s*\)/g)) {
            // An interpolated template literal is a computed lookup.
            if (match[1] === '`' && match[2].includes('${')) continue;
            if (!known.has(match[2])) {
                missing.add(match[2]);
            }
        }
        if (missing.size > 0) {
            offenders.push({ name, ids: [...missing].sort() });
        }
    }
    return offenders;
}

export async function getScriptSourceContractMetrics() {
    if (!scriptSourceContractMetricsPromise) {
        scriptSourceContractMetricsPromise = (async () => {
            const [templates, scripts] = await Promise.all([templateSources(), scriptSources()]);

            const offenders = unresolvedElementIds(
                scripts,
                markupElementIds(templates.map(({ source }) => source)),
            );
            scriptContractOffenders = Object.freeze(
                offenders.map(({ name }) => `app/static/js/${name}`),
            );

            return { scriptElementIdMissingFromMarkup: offenders.length > 0 };
        })();
    }

    return scriptSourceContractMetricsPromise;
}

/**
 * Every source contract at once, for callers with no per-view scoping.
 * @returns {Promise<Record<string, boolean>>}
 */
export async function collectSourceContractMetrics() {
    const [jobs, settings, assets, scripts] = await Promise.all([
        getJobsSourceContractMetrics(),
        getSettingsSourceContractMetrics(),
        getAssetSourceContractMetrics(),
        getScriptSourceContractMetrics(),
    ]);

    return { ...jobs, ...settings, ...assets, ...scripts };
}

/**
 * Turns a metric bag into the violated contracts, in report order.
 * @param {Record<string, boolean>} metrics
 * @param {readonly string[]} [keys] subset to consider
 * @returns {{ key: string, message: string, files: readonly string[] }[]}
 */
export function sourceContractViolations(metrics, keys = SOURCE_CONTRACT_KEYS) {
    return keys
        .filter((key) => metrics[key])
        .map((key) => {
            // A contract that discovers its own offenders registers a getter
            // instead of a fixed list, so the annotation points at the file
            // that broke it rather than at every file the check may read.
            const files = SOURCE_CONTRACT_FILES[key];
            return {
                key,
                message: SOURCE_CONTRACT_MESSAGES[key],
                files: (typeof files === 'function' ? files() : files) || [],
            };
        });
}
