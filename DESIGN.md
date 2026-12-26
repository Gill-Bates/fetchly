# Design

## 1 Scope, status and normative language

Status: Draft. The baseline is documented; verification is pending (1.3). Updated 2026-12-26. This contract governs the fetchly web UI: the shared shell (`base.html`, `macros/navbar.html`, footer), the dashboard (`index.html`: submission form, preview, stats, jobs list), the job detail page (`job.html`: metadata, player, trim editor, stem separation), Settings (`settings.html`: General, Processing, Integrations, Security, System, Changelog), the standalone login screen (`login.html`), the share error page (`share_error.html`), the shared dialogs and toasts, and every future UI route. It records the visual and interaction language that exists today and is not a redesign. Where the code deviates from a rule, the deviation is listed in 10.5 as an open requirement. A change to a shared rule or component updates this document and its owning check in the same change.

The documentation site (`docs/`, Zensical) is out of scope.

### 1.1 Normative language

| Word | Meaning |
| --- | --- |
| MUST, MUST NOT | A verifiable requirement. It names a check, or states why it cannot be automated. |
| SHOULD, SHOULD NOT | The default. A deviation needs a reason in the change that deviates. |
| MAY | A permitted variation. Choosing it needs no exception. |

- **DC-NORM-1** Every numbered `DC-*` rule and every row of a rule table is binding. MUST and MUST NOT, SHOULD and SHOULD NOT, MAY set the degree. A rule written as a plain statement is a MUST. Unnumbered text describes how something works or gives rationale and adds no requirement.
- **DC-NORM-2** Rules have stable IDs (`DC-<AREA>-<n>`). A test, a code comment or a later change references the ID. An ID is never reused for a different rule.
- **DC-NORM-3** Absolute words (always, every, never, only, exactly) hold inside the scope the sentence names. Where no scope is named, the scope is the section that contains the rule. An absolute rule has no exception unless an exception row (DC-EXC-1) exists.
- **DC-NORM-4** A numeric requirement states unit, scope and measurement condition. A tolerance is a named constant in the owning test, not contract text.

### 1.2 Measurement vocabulary

| Term | Definition |
| --- | --- |
| CSS viewport | Width x height in CSS pixels, for example 320x640, 390x844, 1440x1200. |
| Reflow | No horizontal page scroll at a CSS viewport 320 px wide. |
| Compact band | The jobs-feed layout used up to 1024 px wide, and up to 1366 px on a coarse pointer (touch iPads). |
| Evidence level E-ENGINE | A desktop or emulated-device run in Chromium, WebKit or Firefox, in practice the ui-lint audit (`tools/ui-lint/run-ui-lint.mjs`, `DEVICE_PROFILES`). Playwright WebKit with an iPhone or iPad profile is E-ENGINE. |
| Evidence level E-IOS | A run on a real iPhone or iPad, or in the iOS Simulator. |

- **DC-MEAS-1** A reflow check MUST use a CSS viewport 320 px wide. A label such as "200 % zoom" MUST NOT name a run that only changes the device pixel ratio.
- **DC-MEAS-2** Behaviour specific to iOS (on-screen keyboard, browser chrome, safe areas, input zoom, momentum scrolling) MUST be reported as "unverified" until an E-IOS run is recorded. E-ENGINE results, including the WebKit iPhone and iPad profiles of ui-lint, do not change that status.

### 1.3 Verification status

Each rule is Documented, Automated (gate), Automated (audit), or Partly automated. Section 10.1 maps critical rules and names the exact coverage; an unmapped rule is Documented.

| State | Meaning |
| --- | --- |
| Automated (gate) | A static, unit or lint check runs in the CI gate (`ci.yml`: pytest, ESLint, Stylelint, `npm run lint:contracts`, `node --test`). |
| Automated (audit) | The Playwright ui-lint audit (`ui-audit.yml`) checks it. It runs on pull requests to `main` that touch `app/static/**`, `app/templates/**`, `app/routes/**` or `app/main.py`, and on demand. A run is evidence only for the engine, profile and date it names. |
| Partly automated | A named check covers part of the rule. The remainder is Documented. |
| Documented | The requirement has no check covering it in full. |

- **DC-STATUS-1** This document stays Draft until the critical rules in 10.1 are Automated and a full audit run of the matrix in 10.2 is recorded as passed. A rule MUST NOT be described as protected unless it is Automated.

## 2 Precedence and exceptions

- **DC-PREC-1** When rules conflict, the higher level wins:
  1. Repository instructions, security boundaries and applicable accessibility requirements, then unchangeable product decisions (section 3 and the Content Security Policy).
  2. Global invariants (sections 4 and 5: tokens, shell, scrolling, focus; the state taxonomy of 6.1).
  3. Component contracts (section 6). They refine a global invariant and MUST NOT silently contradict it.
  4. Cross-cutting accessibility and interaction contracts (sections 7 and 8).
  5. Feature contracts (section 9).
  6. Implementation, tests and code comments. They are evidence, not norms.
- **DC-PREC-2** A conflict is resolved in the same change by correcting the lower item or by adding an exception row. Existing code or a passing test is never a reason to keep a contradiction.
- **DC-PREC-3** A level-1 rule changes only by an explicit product decision. Security boundaries and repository instructions retain their own authority. It is never relaxed through an exception row.
- **DC-PREC-4** A valid exception row (DC-EXC-1) modifies the one rule it names, within its stated scope, and then takes precedence over that rule. It cannot modify a level-1 rule. A candidate without a test is not an exception; it is listed in 10.5 and the rule applies in full.
- **DC-EXC-1** An exception is a row in the exception table of the rule it modifies, with: ID (`DC-EX-<AREA>-<n>`), scope (surface and selector), rationale, owner (file) and the test that proves it. A row without a test is invalid and does not take effect (DC-PREC-4). Existing standalone login and public share layouts are explicitly scoped variants of DC-SHELL-1, not exceptions.
- **DC-EXC-2** An exception is bounded by its scope and sets no precedent. A second surface with the same need extends the row or adds a shared variant (DC-EXT-2).
- **DC-EXC-3** Section 9 indexes all exception rows. The row stays with its rule, so each rule has one home.

## 3 Design principles and unchangeable product decisions

fetchly is a self-hosted media downloader. A user pastes a link, sees a preview, starts a download and later trims, analyses, separates stems or shares the result. It is used on a desktop and on a phone or tablet, so all three are first-class.

### 3.1 Principles

- **DC-PRIN-1** The UI uses one token system (section 4), Bootstrap 5 components refined in `style.css`, server-rendered HTML with hand-written ES modules, and visible text labels next to colour.
- **DC-PRIN-2** Colour MUST NOT be the only carrier of status, selection or direction. A second cue (text, an icon, shape, position) is required (WCAG 2.2 SC 1.4.1).
- **DC-PRIN-3** Decorative effects (the page gradient, the navbar blur, the logo easter egg) MUST NOT compete with status information or reduce contrast below the levels of 7.2.
- **DC-PRIN-4** One clear primary action per view: on the dashboard it is Start Download. An action that cannot succeed is disabled with a perceivable reason rather than allowed to fail (DC-BTN-5).
- **DC-PRIN-5** Labels are short, concrete English terms already established in the product (Start Download, Output format, Watermark, Integrations). User-visible text is English.

### 3.2 Unchangeable product decisions

A change to one of these needs a new product decision (DC-PREC-3).

| ID | Decision | Scope |
| --- | --- | --- |
| DC-PD-1 | The UI is dark-only. `base.html` sets `data-bs-theme="dark"`, `<meta name="color-scheme" content="dark">` and `theme-color` `#0f172a`; `:root` sets `color-scheme: dark`. There is no light theme and no theme switch. | All pages. |
| DC-PD-2 | Brand accent `--primary` `#5b5fdc` (hover `--primary-hover` `#4f46e5`) for primary actions, active tabs and highlights, on the base surface `--base` `#0f172a`. | All pages. |
| DC-PD-3 | Fonts are self-hosted: Roboto Flex (variable, `font-display: swap`) for text and Material Symbols Outlined (`font-display: block`) for icons, both as `woff2` under `static/fonts/`. Bootstrap and WaveSurfer.js are vendored under `static/vendor/`. The CSP (`app/main.py`: `font-src 'self'`, `style-src 'self'` plus a nonce) forbids any font, stylesheet or script from another origin. A link the user follows (GitHub in the footer) is not a request. | Application pages. |
| DC-PD-4 | No frontend framework and no build step. Templates are Jinja2; behaviour lives in ES modules under `static/js/`, hooked through IDs and `data-*` attributes. No executable inline `<script>` blocks; inert `application/json` bootstrap data is permitted. | All pages. |
| DC-PD-5 | Static assets are addressed through `asset_url()`, which appends the content hash. A hand-written `?v=` token is forbidden; the font preloads in `base.html` are the documented exception (`app/utils/assets.py`). | All templates. |
| DC-PD-6 | Navigation is flat: the fixed top navbar (`macros/navbar.html`) with the logo (link to the dashboard), Back, Settings and Logout as the page requires. Settings sections are tabs (6.4), not separate routes. | Application shell. |
| DC-PD-7 | Live job updates arrive over Server-Sent Events (`/events`, `events.js`) and patch the DOM in place; the page never reloads to show progress. | Dashboard, job page. |

### 3.3 Extension rules

- **DC-EXT-1** Extend the nearest existing page or component pattern. Do not introduce a parallel design system. Application pages extend `base.html` and use `ui-card`, `settings-grid`, `ui-badge`, the status components of 6.1 and the patterns of section 6. Login keeps its standalone layout and `login.css`.
- **DC-EXT-2** Reuse an existing component or variant first. A shared variant is added only for an intentional, reusable difference. A one-off colour, spacing, radius, shadow or type variant for a single page is not allowed.
- **DC-EXT-3** A page arranges its own content but MUST NOT redefine the palette, common controls or the appearance of a shared component.
- **DC-EXT-4** A visual change MUST NOT change a route, an API contract, a stored setting, keyboard support, element IDs, `data-*` hooks or Bootstrap hooks that scripts read.
- **DC-EXT-5** An interactive component defines each applicable state: default, hover, focus, active, disabled, loading, empty, success, error. A state that does not apply is stated as not applicable in the component's spec or test.
- **DC-EXT-6** New presentation rules go to the stylesheet, not to inline styles or `style` attributes. Allowed from script: computed geometry (progress width, slider position, trim region, player waveform) written through the CSSOM, which the CSP permits.
- **DC-EXT-7** Class names are BEM kebab-case (`block__element--modifier`); IDs follow the existing camelCase or kebab-case convention and remain stable because scripts look them up by name. Check: Stylelint `selector-class-pattern`, `selector-id-pattern`.

## 4 Design tokens and technical owners

### 4.1 Token rules

- **DC-TOK-1** Tokens are custom properties in the `:root` block of `style.css`: colours (`--primary`, `--primary-hover`, `--primary-text`, `--success`, `--danger`, `--warning`), raw-value palette tokens (`--white-aN`, `--black-aN`, `--ink-aN`, `--navy-aN`, `--indigo-aN`, `--sky-aN`, `--primary-aN`, `--green-aN`, other hue families `--cRRGGBB-aN` with N the alpha percent, and solid `--hex-RRGGBB`, for glows, gradient stops, overlays and the star field), text (`--text-on-accent` for text on a filled accent, `--text-default`, `--text`, `--text-strong`, `--text-muted`, `--text-hint`, `--text-weak`), surfaces (`--base`, `--surface`, `--surface-60/90/95`, `--surface-solid`, `--surface-strong`, `--surface-elevated`, `--surface-hover`, `--surface-success-row`, `--surface-danger-row`), borders (`--border`, `--border-strong`, `--border-dashed`), focus (`--focus-ring`), status pill tones (`--status-{primary,success,neutral,danger}-{text,bg}`), elevation in three levels (`--shadow-raised` for the navbar and cards, `--shadow-overlay` for popovers, menus and toasts, `--shadow-modal` for dialogs), spacing (`--space-1` to `--space-6`, an 8 px grid with a 4 px half step), radius (`--radius-sm` 8, `--radius-md` 12, `--radius-lg` 14, `--radius-xl` 18, `--radius-pill`, `--card-radius` 18), control sizing (`--control-height` 44, `--control-height-sm` 40), navbar geometry (`--nav-height` 64, `--nav-offset`), blur (`--blur-md`) and the z-index scale (6.8). A component that needs a local value (the update badge's `--update-badge-*`) derives it from these tokens.
- **DC-TOK-2** A raw colour (hex, `rgb()`, `rgba()`) appears only in a token definition and in the cases of the exception table below. A component reads a token or a `color-mix()` of tokens. Overlays, glows and gradient stops read a palette token from DC-TOK-1 (`var(--white-a8)`), never a literal in a component rule.
- **DC-TOK-3** `color-mix()` is required (Baseline 2023). The translucent surfaces are defined as `color-mix()` inside `@supports (color: color-mix(in srgb, white, black))`, with opaque fallbacks in the plain `:root` block. A component MUST NOT add a static fallback declaration before a `color-mix()` declaration, because a `var()` value parses as valid and drops the fallback (comment in `style.css`).
- **DC-TOK-4** `--primary` is a fill colour (white text on it reaches 5.1:1). As text on a dark surface it fails 4.5:1; text in the accent colour uses `--primary-text` (`#818cf8`, 6.0:1 on `--surface`). The two MUST NOT be swapped.
- **DC-TOK-5** A value that CSS and JavaScript both need has one source. Script reads the CSS custom property with `getComputedStyle` or the server-rendered `data-*` contract (`data-status-contract`); script MUST NOT hold a second copy of a colour or breakpoint.
- **DC-TOK-6** `!important` is allowed only to override Bootstrap utilities or third-party inline styles and in the reduced-motion reset, with a comment that names the target. It MUST NOT be used for focus, modals or tabs. Existing uses are reviewed when their rule is touched.
- **DC-TOK-7** Non-essential animation MUST be disabled under `prefers-reduced-motion: reduce`. `style.css` has a global reset (animation none, `transition-duration` `.01ms`, `scroll-behavior: auto`); motion that is decorative (logo pulse, footer slide-in) is additionally gated behind `prefers-reduced-motion: no-preference`.
- **DC-TOK-8** Icons are Material Symbols Outlined (`.material-symbols-outlined`), with `aria-hidden="true"` when decorative. The same action uses the same icon everywhere.

| ID | Exception to | Scope | Rationale | Owner | Test |
| --- | --- | --- | --- | --- | --- |
| (none) | | | | | |

### 4.2 Owners

- **DC-OWN-1** `style.css` owns the tokens, shell, navbar, footer, buttons, forms, cards, badges, tables, the jobs list, the job page, settings, toasts and dialogs. `login.css` owns the standalone login screen. Scripts own behaviour and state, never appearance. New rules go to these owners and reuse the shared tokens.
- **DC-OWN-2** Each topic has one normative section and one owner per layer. A change edits the owner, not a copy.

| Topic | Normative rule | CSS owner | JS owner | Template owner | Test owner |
| --- | --- | --- | --- | --- | --- |
| Tokens, focus | 4.1, 5.5 | `style.css` `:root` | none | `base.html` | Stylelint; ui-lint axe |
| Shell, navbar, footer | 5.1 | `style.css` (`.app-root`, `.app-shell`, `.top-navbar`, `.wb-footer`) | `navbar-logo.js` | `base.html`, `macros/navbar.html` | `tests/test_mobile_settings_layout.py`; ui-lint |
| Job status display | 6.1 | `style.css` (`.status-pill*`) | `utils.js`, `jobs.js`, `job.js` (from `data-status-contract`) | `index.html`, `job.html` | `tests/test_status_mapping_parity.py` |
| Information badges | 6.1 | `style.css` (`.ui-badge`) | none | page templates | none |
| Update status | 6.1, 9.4 | `style.css` (`.settings-update-*`, `.settings-app-update-*`) | `update-status.js` | `settings.html` | `tests/js/update-status.test.mjs` |
| Toasts | 6.2 | `style.css` (`.fx-toast*`) | `toast.js` | none (container built by script) | `tests/js/toast.test.mjs` |
| Settings fields and hints | 6.2, 9.4 | `style.css` (`.setting-hint*`, settings controls) | `settings.js` | `settings.html` | `npm run lint:contracts` (`settingsHint*`, `settingsSaveToast*`) |
| Confirmation dialog | 6.3 | `style.css` (`.modal-*`) | `confirm.js` | none (built by script) | `tests/js/confirm-modal.test.mjs` |
| Cookie paste dialog | 6.3 | `style.css` (`.cookie-connect-*`) | `cookie-paste.js` | `settings.html` | `tests/js/cookie-paste-modal.test.mjs` |
| Settings tabs | 6.4 | `style.css` (`.settings-tabs`) | Bootstrap tab plugin, `settings.js` | `settings.html` | `tests/js/shared-helpers.test.mjs` (persistence, storage failures, strip-only scrolling); `tests/js/ui-lint-source-contracts.test.mjs` (Changelog wiring) |
| Cards and grids | 6.5 | `style.css` (`.ui-card*`, `.settings-grid*`, `.stat-card`) | none | page templates | `tests/js/ui-lint-source-contracts.test.mjs` (Processing and Integrations source layout) |
| Jobs list | 9.1 | `style.css` (`#jobsCard`, `.jobs-*`) | `jobs.js`, `events.js` | `index.html` | `npm run lint:contracts` (`jobs*`); `tests/js/events-reconcile.test.mjs` |
| Element IDs | 3.3 | none | all modules | all templates | `npm run lint:contracts` (`scriptElementIdMissingFromMarkup`) |

## 5 Shell, viewport, scrolling and navigation

### 5.1 Shell and viewport

- **DC-SHELL-1** Application pages use the skip link, `.app-shell`, fixed navbar, `main#main-content.app-main.app-shell-container` and `.wb-footer`. Login and the public share error page retain the skip link and `main#main-content`, while replacing the main layout and omitting the navbar and footer. Login uses `login.css`.
- **DC-SHELL-2** The document is the vertical scroller. `.app-root` has `min-height: 100dvh` (with a `100vh` fallback) and `padding-top: var(--nav-offset)` so content starts below the fixed navbar.
- **DC-SHELL-3** The footer is a flex sticky footer: it sits at the viewport bottom on a short page and after the content on a long one. It MUST NOT cover content. Check: `tests/test_mobile_settings_layout.py` (space before the footer on mobile).
- **DC-SHELL-4** The fixed navbar MUST NOT hide a focused control or an anchor target. A new fixed or sticky element offsets itself from `--nav-offset`, as the toast container does.
- **DC-SHELL-5** Every page has exactly one `h1`. The default is visually hidden ("fetchly"); a page with a visible title overrides `page_heading`.
- **DC-VP-1** A height tied to the viewport MUST use `dvh` or `svh` (or a flex chain), with a `vh` fallback only as the consecutive progressive-enhancement declaration that Stylelint allows.
- **DC-VP-2** `viewport-fit=cover` is not set, so `env(safe-area-inset-*)` resolves to 0. A component that relies on a safe-area inset needs `viewport-fit=cover` first, in the same change.

### 5.2 Scroll ownership

- **DC-SCROLL-1** The document scrolls vertically. A bounded scroll region is allowed only where listed here, with an accessible name or a keyboard route.
- **DC-SCROLL-2** Scroll regions MUST NOT nest.
- **DC-SCROLL-3** A bounded region sets `overscroll-behavior: contain` on its scrolling axis and gets its height from the layout chain or a `max-height`, not a fixed `height`.

| Region | Axis | Where | Owner |
| --- | --- | --- | --- |
| Jobs list `.jobs-list-shell` | vertical | Dashboard job history on wide screens. Infinite scroll is driven by an `IntersectionObserver` rooted at this scroller. In the compact band the list flows with the page. | `style.css`, `jobs.js` |
| `.table-responsive` | horizontal | Wide tables; vertical overflow hidden, thin scrollbar. | `style.css` |
| Settings tab strip `.settings-tabs` | horizontal | Settings. One row, scrollbar hidden. | `style.css` |

- **DC-SCROLL-4** A live update (SSE patch, poll) MUST NOT change the scroll position of the page or of the jobs list, and MUST NOT rebuild an unchanged row.

### 5.3 Breakpoints

- **DC-BP-1** Viewport breakpoints in use, all in `style.css`: 360 px and 399.98 px (narrow-phone refinements), 575.98 px / 576 px (phone versus small tablet), 767.98 px / 768 px (phone versus tablet; Integrations layout, DC-SET-6), 992 px, 1024 px (compact jobs feed), 1200 px (Integrations platform list goes three-column and Lalal.ai details stack), and 1366 px combined with `pointer: coarse` (touch iPads keep the compact feed). Input-type queries: `pointer: coarse`, `hover: none`, `hover: hover` with `pointer: fine`. A new viewport breakpoint is a reusable layout decision: it is added to this list with its reason in the same change.
- **DC-BP-2** Breakpoint edges follow Bootstrap: a `max-width` query ends at `.98` below the next `min-width` (767.98 / 768).
- **DC-BP-3** Touch sizing is keyed on the pointer, not on a width: navbar icon buttons and other targets grow on `pointer: coarse`.

### 5.4 Navigation

- **DC-NAV-1** The first focusable element is the skip link `.skip-link` to `#main-content` (WCAG 2.4.1). It is hidden until keyboard focus and then pinned above the navbar.
- **DC-NAV-2** Navbar buttons are icon buttons (`.btn-icon`) with `aria-label` and `title` (Back to Dashboard, Settings). Logout is a text button inside a POST form with the CSRF token.
- **DC-NAV-3** The logo is a link to `/` named "fetchly". Its hover and tap animations are decorative and motion-gated (DC-TOK-7).

### 5.5 Focus policy

- **DC-FOCUS-1** One global rule draws the indicator: `:focus-visible` gets `outline: 2px solid var(--focus-ring)` with `outline-offset: 2px`; buttons and form controls additionally get `box-shadow: 0 0 0 3px var(--focus-ring)`. `:focus:not(:focus-visible)` draws nothing, so a pointer click on a button shows no ring.
- **DC-FOCUS-2** `--focus-ring` is `#818cf8` and MUST reach at least 3:1 against the page background, the card surface and `--surface-elevated` (WCAG 1.4.11).
- **DC-FOCUS-3** A component MAY restate the focus indicator for its own geometry (tabs, the update badge, the jobs quick filter, `#submitBtn`), but MUST use `--focus-ring` and MUST NOT remove the indicator without an equally perceivable replacement.

## 6 Shared components and binding variants

### 6.1 State taxonomy and badges

| Kind | Examples | Component | Never |
| --- | --- | --- | --- |
| S1 Job status | Queued, Downloading, Done, Error, Cancelled | `.status-pill` with a tone (`-primary`, `-success`, `-secondary`, `-danger`), the status word and an icon | Colour alone; a status word that differs from the server contract |
| S2 Integration state | Valid, Expired, Connected | Bootstrap `.badge` with a `bg-*` tone | `.ui-badge` |
| S3 Information, not state | Slider values, version chips, cookie details, step markers, empty states | `.ui-badge` (no `.badge` class) | A state tone |
| S4 Update check | Up to date, Update available, Check unavailable, Checking, Pre-release | The update badge family (`.settings-update-status`, `.settings-update-badge`, `.settings-app-update-badge`) with `data-state` | A second badge geometry per state |
| S5 Message severity | Error, warning, success, info | Toasts (DC-MSG-1) and `.alert` | A badge |

- **DC-STATE-1** Job status words and tones come from the server's status contract (`status_contract()`, rendered as `data-status-contract` on `<html>`). Scripts MUST NOT keep their own status list. Check: `tests/test_status_mapping_parity.py`.
- **DC-STATE-2** A status component keeps its visible text; an icon or colour is the second cue, never the only one.
- **DC-STATE-3** `.badge` is reserved for real states (S2); its `bg-*` utilities are `!important`. Information chips use `.ui-badge`, so "is this a state?" is answerable from the markup.
- **DC-STATE-4** The update badge family has one geometry. A state changes only `--update-badge-color`, `-bg` and `-border`; size, padding and typography come from the shared rule, so a state change causes no layout shift. "Update available" is the link; the other states are plain labels. The checking icon spins only without reduced motion.
- **DC-STATE-5** A new state kind, or a kind shown with another component, needs a row in the table above or an exception row.

### 6.2 Buttons, fields and messages

#### Buttons

- **DC-BTN-1** `.btn-primary` uses `--primary` and `--primary-hover` and themes its disabled and focus states; no Bootstrap blue shows.
- **DC-BTN-2** A view SHOULD have one primary action. Secondary actions use `btn-outline-secondary`; destructive ones `btn-outline-danger` or, in a confirmation, `btn-danger`.
- **DC-BTN-3** An icon-only button (`.btn-icon`) has an `aria-label` and a `title`. It is at least 40 px on fine pointers and 44 px on coarse pointers.
- **DC-BTN-4** A busy button shows a spinner or loading text inside its text wrapper, keeps its width and prevents a duplicate submit.
- **DC-BTN-5** An action that cannot succeed stays visible and is `disabled` with the shared disabled look, and its reason is perceivable: the button references the explanation with `aria-describedby`, and the submit handler refuses as well, so Enter cannot bypass the disabled state. Example: Start Download while the preview reports an error (9.1).

#### Fields

- **DC-FORM-1** Every field has a visible `<label for>`; toggles use `.form-check-label`. A placeholder never replaces a label; placeholders render quieter than entered values.
- **DC-FORM-2** A switch is a checkbox in `.form-check.form-switch`.
- **DC-FORM-3** A field uses the `type`, `inputmode` and `autocomplete` that match its data.
- **DC-FORM-4** On a coarse pointer, text inputs render at least 16 px so iOS does not zoom (unverified on iOS, DC-MEAS-2). Controls use `--control-height` (44 px).
- **DC-FORM-5** Disabled and read-only controls keep the dark look; no bright browser default shows.
- **DC-FORM-6** A field-level error uses Bootstrap `.invalid-feedback` / `aria-invalid` tied to the field. A form-level error uses an `.alert` with `role="alert"` (`#formError`, `#passwordError`).

#### Messages

- **DC-MSG-1** Toasts come from `showToast(message, type, duration)` in `toast.js` (`toast.success`, `.error`, `.warning`). Types: `success`, `danger`, `warning`, `info`, each with its Material icon (`check_circle`, `error`, `warning`, `info`). Each toast is its own live region: `role="alert"` for errors, `role="status"` otherwise; the container is a plain wrapper so nothing is announced twice. Default duration 3 s; every toast has a close button. The container is fixed top right below the navbar (`--nav-offset`) at `--z-toast`.
- **DC-MSG-2** Settings autosave is quiet: success shows nothing inline; an error is a toast. No inline save-status row is rendered. Check: `npm run lint:contracts` (`settingsSaveToastContractBroken`).
- **DC-MSG-3** Settings explanation hints use the info-icon hint style (`.setting-hint.setting-hint--with-icon` with a decorative `info` icon) and share the global 4 px spacing rule. Check: `settingsHintContractBroken`, `settingsHintSpacingContractBroken`.
- **DC-MSG-4** Help, error and result text reserves its space or appears in place so it causes no layout jump in the surrounding card.

### 6.3 Dialogs

- **DC-MODAL-1** All dialogs are Bootstrap `.modal` with `.modal-dialog-centered`, a `.modal-header` with `.modal-title`, `.modal-body` and, for an actionable dialog, `.modal-footer`. Dialog surfaces MUST be opaque (`--surface-strong`) so page content never shows through. Desktop `.modal-content` remains translucent and is an open requirement (10.5).
- **DC-MODAL-5** Each modal has an accessible name and modal semantics. Opening it moves focus inside; Tab and Shift+Tab remain inside; Escape closes it; closing returns focus to the invoking control.
- **DC-MODAL-2** A destructive confirmation uses `confirmModal()` from `confirm.js` (one reusable node). The native `confirm()` MUST NOT be used. Check: `tests/js/confirm-modal.test.mjs`.
- **DC-MODAL-3** Cancel is `btn-outline-secondary`; the confirming action names the consequence and is `btn-danger` when destructive.
- **DC-MODAL-4** A dialog MUST NOT use inline `style` or hard-coded colours.

### 6.4 Tabs

- **DC-TAB-1** Settings tabs are `ul.nav.settings-tabs` with `role="tablist"`, buttons `role="tab"` with `aria-controls`, and `section.tab-pane` panels with `role="tabpanel"`. The active tab is a filled pill in `--primary`; inactive tabs are outlined pills.
- **DC-TAB-3** The active tab exposes `aria-selected="true"` and its panel relationship. Arrow keys move between tabs and activation follows Bootstrap’s automatic tab behaviour; focus and selection stay synchronized.
- **DC-TAB-2** The tab strip is one row that scrolls horizontally with a hidden scrollbar on narrow screens (5.2). The clipped last tab signals more; there is no "More" control.
- **DC-TAB-4** Switching between any of the six Settings tabs keeps the top of the main content, tab strip and first panel title stable. Activating, restoring or focusing a clipped tab reveals it by scrolling only the strip horizontally, without vertical page movement. `settings.js` remembers the selected tab in session storage across reloads; unknown targets or unavailable storage leave the default tab usable.

### 6.5 Cards, grids and tiles

- **DC-CARD-1** A card is `.ui-card` with `--card-radius`, a `--border` frame and the elevated surface; `.ui-card-header` and `.ui-card-body` structure it. Variants: `--primary`, `--flush`, `--stat`.
- **DC-CARD-2** Settings content sits in `.settings-grid`: `auto-fit` columns of at least 380 px. `.settings-grid--cols-2` caps a grid at two tiles per row; `.settings-grid--cols-1` forces one full-width column (the Processing tab: Output format above Watermark). A titled tile (`.settings-grid-item--titled`) carries its heading inside the grid item so two groups share a row; below 768 px all grids collapse to one column.
- **DC-CARD-3** Cards in the same grid row have equal height (stretch) without a fixed `height`.
- **DC-CARD-4** A stat tile (`.stat-card`, `macros/stats.html`) shows the number and unit as one block; on a phone a short caption replaces the full label. Missing data shows a placeholder value and does not collapse the tile.
- **DC-CARD-5** Size from content: minimum plus growth, wrapping by default. Truncation is allowed only where the full value stays in the accessible name or `title`. Long machine values (versions, paths) wrap with `overflow-wrap: anywhere` rather than overflow.

### 6.6 Tables

- **DC-TABLE-1** A wide table sits in `.table-responsive` (horizontal scroll only). A table with `table-layout: fixed` lets descriptive cells wrap and keeps its action column on one line.
- **DC-TABLE-2** Table action buttons sit in `.action-buttons` and follow DC-BTN-3.

### 6.7 Media and audio visualisation

- **DC-MEDIA-1** The job player and trim editor use the vendored WaveSurfer.js. Its stylesheet is allowed only through the per-request CSP nonce (`data-wavesurfer-csp-nonce`); no other inline style is permitted.
- **DC-MEDIA-2** Waveform and region colours come from tokens. A region or selection is also identified by its handles and time labels, not by colour alone.

### 6.8 Overlays and stacking

- **DC-STACK-1** Global `z-index` comes from this scale; a new global layer takes a slot here in the same change:

| Layer | z-index | Owner |
| --- | --- | --- |
| Sticky elements | `--z-sticky` (10) | `style.css` |
| Navbar | 1030 (Bootstrap `.fixed-top`) | Bootstrap |
| Dialog backdrop, dialog | 1050, 1055 (Bootstrap) | Bootstrap |
| Popovers, title popover, skip link | `--z-popover` (1100) | `style.css` |
| Toasts | `--z-toast` (1110) | `.fx-toast-container` |

  A local stacking value (1 to 20 inside a component) is allowed and stays inside its own stacking context.
- **DC-OVL-1** A centred dialog keeps itself fully visible in the viewport; a fixed pixel size that can overflow is not allowed.
- **DC-OVL-2** A toast is placed in the toast container and never centred like a dialog.

## 7 Responsive behaviour and accessibility

### 7.1 Responsive behaviour

- **DC-RESP-1** Every page reflows to a 320 px viewport without horizontal page scroll and keeps all content and function. A horizontal scroller is allowed only where 5.2 lists it.
- **DC-RESP-2** In the compact band the jobs list is a card feed instead of a table; downloadable jobs keep the same Share/Details menu as on desktop. Check: `jobsMobileShareActionMissing`.
- **DC-RESP-3** Touch targets are at least 44 px on coarse pointers (DC-BTN-3, DC-FORM-4). Desktop sizes stay unchanged.

### 7.2 Accessibility

- **DC-A11Y-1** Landmarks: the navbar `nav`, one `main#main-content`, `footer`. `<html lang="en">`.
- **DC-A11Y-2** One `h1` per page (DC-SHELL-5); card titles follow in order.
- **DC-A11Y-3** An icon that carries meaning has an accessible name; a decorative icon is `aria-hidden="true"`. A link that opens a new tab has `rel="noopener noreferrer"`.
- **DC-A11Y-4** A live region announces a change once: toasts (6.2), `role="status"` lines for Lalal.ai and the self-update check, `role="alert"` for urgent failures, including form-level errors, error toasts and blocking preview errors.
- **DC-A11Y-5** Body text, muted text and hints meet 4.5:1 on their surface: `--text-muted` and `--text-hint` are lightened for this; Bootstrap's `#6c757d` MUST NOT be used for text. Accent text uses `--primary-text` (DC-TOK-4).
- **DC-A11Y-7** Text can be resized to 200% without loss of content or function.
- **DC-A11Y-6** A complete axe scan (`tools/ui-lint/lib/axe.mjs`, `UI_LINT_AXE_FAIL_ON=serious`) must report no serious or critical violation on login, dashboard and settings in every profile it runs. Passing it is not WCAG conformance; full validation needs manual testing with assistive technology.

### 7.3 Motion and forced colours

- **DC-MOTION-1** Animations stop under `prefers-reduced-motion: reduce` (DC-TOK-7) and leave the element in its resting state.
- **DC-MOTION-2** Under `forced-colors: active` no state may depend on background or fill alone. `style.css` has a minimal forced-colors block; remaining evidence limitations are in 10.5. A new component whose state is carried by background adds a border or a forced-colors rule in the same change.

## 8 Interaction, state and content conventions

### 8.1 Interaction states

- **DC-INT-1** Hover is a background or colour change; it is never the only way to reveal an action (touch devices have no hover).
- **DC-INT-2** A busy control shows a spinner and blocks a duplicate submit (DC-BTN-4). A loading region shows a spinner with `role="status"` or a state line, not a blank area.
- **DC-INT-3** A title tooltip uses the shared `#titlePopover` (`role="tooltip"`) instead of a second tooltip implementation.

### 8.2 Load stability and live updates

- **DC-LIVE-1** SSE updates patch the affected row or tile in place and keep focus and scroll (DC-SCROLL-4). A reconnect reconciles state without duplicating or dropping rows. Check: `tests/js/events-reconcile.test.mjs`, `tests/js/job-page-reconcile.test.mjs`.
- **DC-LIVE-2** Settings status reads are generation-guarded and logo writes serialised, so a slow response cannot repaint a newer state. Check: `settingsStatusReadsUnversioned`.
- **DC-LIVE-3** An asynchronous preview result applies only to the URL it was requested for; a stale response is ignored.
- **DC-LIVE-4** Layout shift is measured by the ui-lint audit where the engine supports it. The audit warns for CLS above 0.1 and fails above 0.25; recent-input shifts are excluded. Check state changes separately when they can move content.

### 8.3 Content voice

- **DC-VOICE-1** Section and card titles are sentence case ("Output format", "Custom logo"). The dashboard primary action "Start Download" and the settings switch "Start Download after Processing" are established names and keep their casing until a product decision changes them.
- **DC-VOICE-2** Buttons name the action, never "OK". A confirmation names the consequence.
- **DC-VOICE-3** An error says what happened and what the user can do next, with a link to the relevant setting where one exists ("Upload a cookie file … Open settings").
- **DC-VOICE-4** User-visible text, console output and log messages are English.

## 9 Feature-specific contracts and justified exceptions

### Exception index

| ID | Rule | Home |
| --- | --- | --- |
| (none) | | |

### 9.1 Dashboard

- **DC-DASH-1** The submission card holds the URL field, the preview (thumbnail, title, available formats), Format and Quality selects and Start Download. The media type choices follow the detected platform at once, so a submit during the preview debounce cannot send a type the platform lacks.
- **DC-DASH-2** When the preview rejects the URL (unsupported or disabled platform, login required), Start Download is disabled (DC-BTN-5) until the URL changes. A preview that is only temporarily unavailable does not block the download and says so.
- **DC-DASH-3** The jobs list infinite scroll uses an `IntersectionObserver` rooted at the local scroller, and paging offsets stay monotonic when rows are trimmed. On desktop the file size shares the Media metadata line, not the Status column. Check: `jobsInfiniteScrollNotObserverBased`, `jobsPagingOffsetContractBroken`, `jobsDesktopFileSizePlacementBroken`.

### 9.2 Job page

- **DC-JOB-1** The job page shows status, metadata, download controls, the player and trim editor, and stem separation when Lalal.ai is enabled. Status uses 6.1 S1; progress uses the thin progress bar variant.
- **DC-JOB-2** Copy actions (URL, job ID) are icon buttons that are disabled when there is nothing to copy and report the result by toast.

### 9.3 Login and share error

- **DC-AUTH-1** Login is a standalone screen styled by `login.css`; `login.html` calls `super()` for `app_styles`, so `style.css` loads first and supplies the tokens, and `login.css` adds only the login layout. A message appears in `#login-message` (`role="status"`, `aria-live="polite"`). The anti-bot honeypot field is invisible and not focusable.
- **DC-SHARE-1** The public share error page uses the standalone share layout and the same generic 404 response for every redemption failure, so it does not disclose whether a token exists. It may list possible reasons without identifying the actual cause.

### 9.4 Settings

- **DC-SET-1** Settings are six tabs: General, Processing, Integrations, Security, System, Changelog, in that order. Settings controls use `.settings-grid` groups (DC-CARD-2). Settings save on change (autosave, DC-MSG-2). Each setting states its own effective time where needed; platform switches also affect queued jobs and retries.
- **DC-SET-2** Range settings (retention, video output format) use the native range input with the Fetchly track (`.settings-range`), tick labels on the track's column lines, and a `.ui-badge` showing the current value. The output-format slider offers Source, H.264, H.265 and AV1. Its three-column table compares mode, quality and compatibility; the active row has an inline marker and highlight. At max quality, processing follows the selected mode and the downloaded streams. Compatible streams are copied; encoding is used only for an incompatible stream or a video watermark.
- **DC-SET-3** The System tab shows host stat tiles, component versions with their update state (S4), and the Fetchly updates card. The changelog has its own labelled panel immediately after System. A component row (`.settings-info-row` with `.settings-version-cell`) is a two-column grid: the name with the installed version below it in subdued monospace on the left, the status vertically centred on the right. Inside these rows the version and status carry no border or background; colour and icon stay, and "Update available" stays the link. Every row has the same minimum height in every state, including while checking, and long versions wrap instead of overflowing.

  The Fetchly updates card is headed "Fetchly updates". Its refresh action is an icon button at the upper right with a 44 px target and an accessible name. Installed and latest versions are shown side by side as large plain text, without badges. One live status message serves every state, including checking, current, update available, pre-release and unavailable. A release link appears only when an update is available. These parts retain the same positions and minimum dimensions as the state changes.
- **DC-SET-4** Integrations show one tile per cookie provider and the Lalal.ai tile, each with its state (S2), details as `.ui-badge`, and its connect action. The cookie paste dialog follows 6.3.
- **DC-SET-5** The Integrations platform list is one compact row per platform: a 28 px icon column, the name (0.9rem, weight 500) with its metadata (`--text-hint`) directly below as one text block that sets the row height, and the native switch vertically centred. No badges, per-platform cards or horizontal scrolling. The label covers the whole row, so the intended touch target is at least 44 px (DC-RESP-3); metadata wraps at narrow widths (DC-RESP-1).
- **DC-SET-6** From 768 px the Integrations tab places Lalal.ai and the four-cookie stack in equal-width columns with matched stretched height, including connected content. Platforms spans both columns on the following row. Cookie tiles stay in one column inside their group. Below 768 px the groups stack in DOM order: Lalal.ai, Cookies, Platforms. Content may grow and the page scrolls as needed; controls remain reachable (DC-RESP-1).

## 10 Regression gates, change procedure and references

### 10.1 Regression gates

| Gate | What it proves | Command |
| --- | --- | --- |
| Stylelint | BEM class and camelCase ID patterns, no invalid hex, no duplicate properties except progressive fallbacks, no `!important` in keyframes, known properties and selectors | `npm run lint:css` |
| ESLint | Script quality of `static/js` | `npm run lint:js` |
| Source contracts | Jobs list wiring, settings toast and hint contracts, guarded status reads, hand-written asset version queries, and literal `getElementById()` references resolvable in the collected sources | `npm run lint:contracts` |
| Script unit tests | Toast, confirm dialog, cookie paste dialog, update status, reconciliation, media types, helpers | `npm test` (`node --test tests/js/*.test.mjs`) |
| Python checks | Status mapping parity, a CSS-source assertion for mobile footer spacing, and settings rendering | `pytest -q tests/test_status_mapping_parity.py tests/test_mobile_settings_layout.py tests/test_runtime_settings.py` |
| UI audit | axe, layout shift, console severity, health, device rendering | `npm run ui-lint` against a running server (10.2) |

#### Rule-to-check map (critical rules)

| Rules | State | Check |
| --- | --- | --- |
| DC-EXT-7 | Automated (gate) | Stylelint `selector-class-pattern`, `selector-id-pattern` |
| DC-PD-5 | Partly automated | `templateAssetVersionHandwritten` detects hand-written version query strings; it does not prove that every asset uses `asset_url()`. |
| DC-EXT-4 (IDs) | Automated (gate) | `scriptElementIdMissingFromMarkup` |
| DC-STATE-1 | Automated (gate) | `tests/test_status_mapping_parity.py` |
| DC-STATE-4 | Partly automated | `tests/js/update-status.test.mjs` covers the state logic; the shared geometry is Documented. |
| DC-MSG-1 | Automated (gate) | `tests/js/toast.test.mjs` |
| DC-MSG-2, DC-MSG-3 | Automated (gate) | `settingsSaveToastContractBroken`, `settingsHintContractBroken`, `settingsHintSpacingContractBroken` |
| DC-MODAL-2 | Automated (gate) | `tests/js/confirm-modal.test.mjs` |
| DC-SHELL-3 | Partly automated | `tests/test_mobile_settings_layout.py` asserts a CSS declaration; rendered footer geometry remains unverified. |
| DC-LIVE-1 | Automated (gate) | `tests/js/events-reconcile.test.mjs`, `tests/js/job-page-reconcile.test.mjs` |
| DC-LIVE-2 | Automated (gate) | `settingsStatusReadsUnversioned` |
| DC-DASH-3, DC-RESP-2 | Automated (gate) | `jobs*` source contracts |
| DC-A11Y-6, DC-LIVE-4 | Partly automated | `npm run ui-lint`; axe defaults to critical failures and CLS ignores recent-input shifts, warns above 0.1 and fails above 0.25 where supported. The CI audit is non-blocking. |
| DC-DASH-2 | Partly automated | `tests/js/shared-helpers.test.mjs` covers `isPreviewRejection()` (HTTP 400 blocks, any other failure does not) and `describeAuthWarning()`; the button wiring in `main.js` runs against the real DOM in `tools/ui-lint/run-browser-contracts.mjs` (`wiring.*` rows). |
| DC-BTN-5, DC-LIVE-3, DC-FOCUS-2 | Automated (browser) | `tools/ui-lint/run-browser-contracts.mjs` (`npm run ui-lint:contracts`): `wiring.*` and `focus.*` rows in Chromium, Firefox and WebKit |
| DC-SET-5 | Partly automated | `tests/test_mobile_settings_layout.py` asserts CSS fragments; it does not measure rendered touch size or narrow-width reflow. |
| DC-CARD-2, DC-SET-1, DC-SET-3, DC-SET-6 | Partly automated | `tests/js/ui-lint-source-contracts.test.mjs` checks Processing column/order, Integrations grid/order and Changelog panel wiring; rendered geometry and the remaining content are not established by these source assertions. |
| DC-TAB-1–4 | Partly automated | `tests/js/shared-helpers.test.mjs` checks persistence, storage failures and strip-only scrolling with a fake DOM; `tests/js/ui-lint-source-contracts.test.mjs` checks Changelog labels and targets. Remaining evidence limitations are in 10.5. |
| DC-TOK-*, DC-FOCUS-*, DC-BP-*, DC-CARD-1, DC-CARD-3–5, DC-STACK-1, DC-RESP-1, DC-RESP-3, DC-MOTION-*, DC-SET-2, DC-SET-4 | Documented | none |

- **DC-GATE-1** The CI gate (`ci.yml`) runs Ruff, pytest, ESLint, Stylelint, the source contracts and `node --test`. A failed check fails the run.
- **DC-GATE-2** A change to a shared component or token runs the checks that own it (4.2) and, for layout changes, the ui-lint audit or an equivalent Playwright check at the viewports of 10.2.

### 10.2 Execution prerequisites

- **DC-EXEC-1** The ui-lint audit has its own npm package and browsers (`npm run ui-lint:install`, once). It targets `UI_LINT_BASE_URL` (default `http://127.0.0.1:8000`), so the app must be running. It is not part of `npm test`.
- **DC-EXEC-2** Locally, a heavy run (the complete audit, a full `npm test`) goes through the repository's run-limiting wrapper where one is provided; browsers come from the repository install, not from a host-level install.
- **DC-EXEC-3** A claim that a layout rule holds names the engine, profile and viewport that proved it.

#### Browser verification matrix

Required for the status change from Draft (DC-STATUS-1): a recorded matrix identifies each applicable page, state, engine and viewport combination, its fixture and result. Run login with authentication enabled, job states with seeded video and audio jobs, and share errors with a controlled invalid link. Exercise dialog, toast, focus and update states on the pages that own them. Record unavailable combinations as unverified. Every applicable combination must pass.

| Axis | Values |
| --- | --- |
| Pages | Login, dashboard (empty, with jobs, with a preview error), job page (video, audio, with stems), every Settings tab, share error |
| Viewports (CSS px) | 320x640, 390x844 (iPhone 13), 768x1024 (iPad Mini), 1024x768, 1194x834 (iPad Pro 11 landscape), 1440x1200 |
| Engines | Chromium, WebKit, Firefox |
| States | Confirmation dialog open, cookie paste dialog open, toast visible, keyboard focus on each control type, update check running |

Existing audit profiles (`DEVICE_PROFILES`):

| Profile | Engine | Viewport | Pages |
| --- | --- | --- | --- |
| desktop | Chromium | 1440x1200 | login, dashboard, settings |
| mobile | WebKit | iPhone 13 | login, dashboard, settings |
| tablet | WebKit | iPad Mini | login, dashboard, settings |
| tablet-landscape | WebKit | iPad Mini landscape (1024x768) | dashboard, settings |
| tablet-wide | WebKit | iPad Pro 11 landscape (1194x834) | dashboard, settings |
| desktop-firefox | Firefox | desktop | login, dashboard, settings |

The existing audit has no 320 px profile and does not fully cover share errors, dialogs, toasts, keyboard focus, text enlargement or `forced-colors`. Job detail and trim checks run only when a suitable job is available; CI starts with an empty database. Login views require authentication fixtures, which CI does not seed. The Integrations row test checks CSS text only; browser evidence for the 44 px target and reflow is unrecorded.

Recorded run status: `npm run ui-lint:contracts` (`tools/ui-lint/run-browser-contracts.mjs`) ran on 2026-12-16 in Chromium, Firefox and WebKit (desktop 1440x1200, WebKit also iPhone 13 emulation) and in forced-colors emulation on all three (not E-IOS). The full matrix above is not recorded: no 320 px, tablet or share-error run, and `npm run ui-lint` was not re-run in that pass.

### 10.3 Evidence levels

- **DC-EVID-1** E-ENGINE proves layout, computed styles and keyboard behaviour for that engine. It does not prove on-screen keyboard behaviour, browser chrome or safe areas on iOS (DC-MEAS-2).
- **DC-EVID-2** A static check proves that a construct exists or is absent in the sources, not that it renders. Reports name both kinds of evidence separately.

### 10.4 Change procedure

- **DC-PROC-1** Before a UI change, find the component and its row in 4.2 and read its normative section. Change the owner, not a copy.
- **DC-PROC-2** The change updates this document and the owning check when it changes a shared rule, adds a component or variant, a token, a breakpoint, a z-index layer, a scroll region or an exception.
- **DC-PROC-3** A change that removes a selector verifies against templates and scripts, not only the stylesheet, that it is unused.
- **DC-PROC-4** Checks run after the last edit; a result from before the last edit is stale.

### 10.5 Open requirements

These deviate from the rules above or lack a check. Each is open until a change closes it; none is an accepted exception.

- **Dialog opacity (DC-MODAL-1).** Desktop `.modal-content` uses a translucent surface. The coarse-pointer override is opaque; the desktop deviation remains open.
- **Static asset ownership (DC-PD-5).** Login and the public share error template reference the logo directly. The current source contract checks manual version queries, not every asset URL.
- **Accessibility interaction (DC-MODAL-5, DC-TAB-3, DC-A11Y-7).** Verify modal and tab keyboard behaviour and 200% text resizing across the applicable pages and engines.
- **Six-tab geometry (DC-TAB-4).** The audit's `auditSettingsTabTitleGap()` covers General, Integrations, Security and System only. Stable main/tab/title top across all six tabs and rendered strip-only reveal remain unverified by that check.
- **Raw colours outside tokens (DC-TOK-2).** Closed on 2026-12-17: no hex, `rgb()` or `rgba()` literal remains outside the `:root` blocks of `style.css` and `login.css` (the two `--login-*` tokens stay in `login.css`). 103 palette tokens carry the former literals with the same computed values; the `SVG` star field, glows and gradient stops read them. A new literal outside `:root` is a defect.
- **Login palette (DC-TOK-1, DC-OWN-1).** `login.html` extends `base.html`, so `style.css` loads before `login.css`. `login.css` no longer redefines `--focus-ring` (its former `box-shadow` value voided the global outline on the login page) or the Roboto Flex `@font-face`; `--login-bg`, `--login-card-bg` and `--login-focus-shadow` derive from shared tokens. `--login-text` (`#f1f5f9`) and `--login-muted` (`#94a3b8`) have no shared equivalent and remain local literals.
- **Disabled-with-reason check (DC-BTN-5, DC-DASH-2, DC-LIVE-3).** The DC-DASH-2 blocking decision is covered by `isPreviewRejection()` and `describeAuthWarning()` tests in `tests/js/shared-helpers.test.mjs`. `npm run ui-lint:contracts` loads the real dashboard and checks the button wiring, `aria-describedby` target, refused submit and stale-preview guard in all three engines (E-ENGINE).
- **Focus ring contrast (DC-FOCUS-2).** `ui-lint:contracts` measures `--focus-ring` against `--base`, `--surface` and `--surface-elevated` on the dashboard and passes (>= 3:1). `login.html` calls `super()` for `app_styles`, so `style.css` loads before `login.css` and the login page, including its skip link, uses `--focus-ring`; the login rows of `ui-lint:contracts` pass in Chromium, Firefox and WebKit.
- **Platform icons.** Every `.platform-pill` renders one neutral scheme (`--surface-hover` tile, `--border-strong` border, `--text-strong` glyph) in the platform list, the cookie cards, the jobs list and the job page; the `platform-pill--<id>` classes are script hooks only. Under `forced-colors: active` the glyph uses `CanvasText`. The cookie paste dialog follows the same neutral scheme: `--cookie-accent` is `--text-muted` and `--cookie-on-accent` is `--base` for every provider, with no per-platform brand accent.
- **Forced colours (DC-MOTION-2).** A minimal `@media (forced-colors: active)` block in `style.css` borders status pills, badges and the update badge, keeps focus outlines, toggles and disabled buttons distinguishable. `ui-lint:contracts` emulates `forced-colors: active` in Chromium, Firefox and WebKit (WebKit reported `forced-colors: active` in the 2026-12-16 run); status carriers keep a border and every focus stop shows an indicator. No Windows High Contrast run is recorded.
- **Axe gate (DC-A11Y-6, closed).** `.github/workflows/ui-audit.yml` sets `UI_LINT_AXE_FAIL_ON=serious` (the local default stays `critical`). The job reports without blocking (`continue-on-error`) and runs without authentication, so login views report SKIP there. A local `npm run ui-lint` with `serious` in Chromium and WebKit, without and with authentication, had no failures on 2026-12-23; job detail views were skipped (no job).
- **Elevation scale (closed).** Shadows use three tokens (DC-TOK-1): `--shadow-raised` (navbar, cards), `--shadow-overlay` (popovers, menus, toasts), `--shadow-modal` (dialogs). The coloured glow and inset shadows are still literals (see raw colours).
- **`!important` count (DC-TOK-6).** 26 uses remain in `style.css`: Bootstrap utility overrides (`.text-muted`, `mb-*`, `.d-none`, `settings-job-stats`), WaveSurfer.js inline-style overrides (`::part()` rules), the mobile body scroll lock and its `html:has(body.modal-open)` counterpart, and the reduced-motion reset. Specificity-only uses were removed; the dead `.job-item__actions` rules were deleted. `login.css` keeps its reduced-motion reset. Review the remainder when its rule is touched.
- **Rule coverage (DC-STATUS-1).** Rules marked Documented in 10.1 have no check; the matrix in 10.2 has not been run.
- **iOS evidence (DC-MEAS-2).** All iOS statements are unverified until an E-IOS run is recorded.

### 10.6 Normative references

- WCAG 2.2: [1.4.1 Use of Color](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color), [1.4.3 Contrast (Minimum)](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum), [1.4.11 Non-text Contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html), [2.4.1 Bypass Blocks](https://www.w3.org/WAI/WCAG22/Understanding/bypass-blocks), [2.4.7 Focus Visible](https://www.w3.org/WAI/WCAG22/Understanding/focus-visible), [2.4.11 Focus Not Obscured (Minimum)](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum).
- MDN: [`prefers-reduced-motion`](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-motion), [`forced-colors`](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/forced-colors), [`color-mix()`](https://developer.mozilla.org/en-US/docs/Web/CSS/color_value/color-mix), [`:focus-visible`](https://developer.mozilla.org/en-US/docs/Web/CSS/:focus-visible).

## Appendix A Rationale and change log

### A.1 Rationale

- Dark-only: the product ships one dark theme; the logo ships white and the surfaces are tuned for it. A light theme would need a second token block and a product decision.
- Two accent tokens: `--primary` works as a fill under white text but not as text on the dark surface, and lightening it would break the fill pair; `--primary-text` covers the other direction.
- `.badge` versus `.ui-badge`: Bootstrap's `bg-*` utilities are `!important` and would override any information chip styled with `.badge`; separating states from information keeps both predictable.
- One update badge geometry: per-state badges of different widths made the System rows jump while a check ran.
- Quiet autosave: an inline "Saved" row on every change was noise; only failures need attention, and they get a toast.

### A.2 Change log

- 2026-12-16: initial draft based on the RCT Manager design contract; baseline documented, verification pending; open requirements listed in 10.5.
