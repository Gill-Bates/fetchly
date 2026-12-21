# Development Setup

Setting up fetchly for local development, outside the container.

## Requirements

| Requirement             | Notes                                                          |
| ----------------------- | -------------------------------------------------------------- |
| Linux                   | Host-stats and process handling are Linux-first                |
| Python 3.14             | `python3.14-venv`, `python3.14-dev`                            |
| `ffmpeg`                | On `PATH`                                                      |
| `git`                   | For version metadata                                           |
| `yt-dlp` + `yt-dlp-ejs` | Installed via pip, deliberately not pinned in `pyproject.toml` |
| `deno`                  | On `PATH` — solves YouTube JS challenges                       |

The standard development install below includes Essentia and `beat_this` for
[BPM analysis](../features/bpm.md), because both are project runtime dependencies.
The app can still start without them when you install only a subset of the
runtime dependencies; BPM analysis is then unavailable.

## Clone and install

```bash
git clone https://github.com/Gill-Bates/fetchly.git
cd fetchly

python3.14 -m venv .venv
source .venv/bin/activate

pip install --upgrade pip
pip install --index-url https://download.pytorch.org/whl/cpu --no-deps \
    $(uvx uv@0.14.0 export --frozen --no-hashes --no-emit-project --no-annotate --no-header | grep -iE '^(torch|torchaudio)==' | sed 's/ ;.*//')
pip install -e ".[dev]"
pip install yt-dlp yt-dlp-ejs

python -c "import torch; assert torch.version.cuda is None"
```

The first `pip install` takes the exact `torch` and `torchaudio` requirements from
`pyproject.toml` and installs them from the CPU index alone. The second one then sees both
as satisfied and takes everything else from PyPI. The last command fails when a CUDA
build slipped in.

`gillbates-country-flags`, `gillbates-geoip`, `gillbates-github-release-checker`,
`gillbates-lalal-ai`, `gillbates-logging` and `gillbates-shutdown-handler` are compiled packages from the private
`Gill-Bates/python-libraries` repository, installed by git tag. The `pip install` above needs
GitHub read access to it (a git credential helper or SSH-rewritten URL). CI builds the wheels
once per run and architecture from the commits in `uv.lock` (`docker/Dockerfile.wheels`, using the
`RELEASE_TOKEN` secret); the tests and the images install those same wheels, checked with
`tools/private_wheels.py`, so nothing else needs the token.

`pyproject.toml` is the single manifest: it holds the release version, the runtime
dependencies, and the `dev` and `docs` extras. It replaced `VERSION`,
`requirements.txt` and `docs/requirements-docs.txt` — a change to any of those three
now happens in one file, and `app/utils/version.py` reads `[project] version` straight
back out at runtime.

The CPU index is a separate install step because pip has no notion of index priority: with
`--extra-index-url` a newer CUDA build from PyPI can win, and it pulls in gigabytes of GPU
code the app never runs. `uv` users skip the extra step: `pyproject.toml` declares that
index `explicit` and binds only `torch` and `torchaudio` to it, which is the same
separation the release resolution and the Dockerfile use.
yt-dlp and `yt-dlp-ejs` stay outside the manifest on purpose, since yt-dlp updates on
its own cadence as platforms change.

`pyproject.toml` pins every direct dependency of the runtime set and of the `dev` and
`docs` extras, and `uv.lock` pins the whole transitive set with hashes. CI and the image install from
`uv.lock`. To add or raise a dependency, edit `pyproject.toml` and run `uvx uv@0.14.0 lock`; commit both files.

Need a flat requirements file — for a tool that only speaks `-r`, or for a scan?
Generate it instead of keeping a second copy:

```bash
uvx uv@0.14.0 export --frozen --no-dev --no-emit-project > requirements.txt   # runtime, hashed, from uv.lock
python tools/pyproject-deps.py docs > requirements-docs.txt
python tools/pyproject-deps.py dev                          # pytest, ruff, pre-commit
```

## Run it

```bash
export FETCHLY_SECRET_KEY="$(openssl rand -base64 32)"
export LOG_LEVEL=debug
export UVICORN_RELOAD=1
export UVICORN_RELOAD_EXCLUDES="data,.git"

python run.py
```

`UVICORN_RELOAD=1` restarts on code changes. Exclude `data/` and `.git/` from the
watch — the database and job files change constantly and would otherwise trigger
reload loops.

Data lands in `data/` relative to the working directory unless `DATA_DIR` says
otherwise.

## Running the tests

```bash
pytest
```

`pytest` picks up its configuration from `[tool.pytest.ini_options]` in
`pyproject.toml`. Tests live in `tests/` — one file per module under test, largely
mirroring `app/`. Some exercise real subprocess calls (ffmpeg) and are naturally
slower.

### JavaScript tests

From the repository root:

```bash
npm install
npm ci --prefix tools/ui-lint   # once — pulls in Playwright, used by one of the tests
npm test
```

`tests/js/*.test.mjs` covers front-end contracts — the CSRF token helper, the
confirmation modal, the cookie-paste dialog, safe-redirect handling — as plain Node
tests, no browser required. `tests/js/ui-lint-devices.test.mjs` is the exception: it
imports `tools/ui-lint/run-ui-lint.mjs`, which depends on Playwright, so `npm test`
fails with `ERR_MODULE_NOT_FOUND` until the `tools/ui-lint` dependencies are installed.

Note the glob: `node --test tests/js/` (the directory form) needs Node 24, so the
`npm test` script spells out `node --test "tests/js/*.test.mjs"` instead.

## Linting

Three linters:

| Target       | Config                            | Run with           |
| ------------ | --------------------------------- | ------------------ |
| Python       | `[tool.ruff]` in `pyproject.toml` | `ruff check .` and `ruff format --check .` |
| Front-end JS | `tools/eslint.config.mjs`         | `npm run lint:js`  |
| CSS          | `tools/stylelint.config.mjs`      | `npm run lint:css` |

`npm run lint` runs both front-end linters; `npm run lint:fix` applies what is safely
fixable. All three run on every push and pull request via
`.github/workflows/ci.yml`.

Ruff's version is set in the `dev` extra in `pyproject.toml`. CI generates its
requirements from that extra with `tools/pyproject-deps.py dev`, so the pipeline
uses the same Ruff version without a separate version setting.

A few rules encode project decisions rather than style:

- **No native browser dialogs.** ESLint's `no-alert` and `no-restricted-globals` fail
  the build on `confirm()`/`alert()`/`prompt()`. Use `confirmModal()` from
  `app/static/js/confirm.js`. The single sanctioned exception is inside `confirm.js`
  itself, on the branch where Bootstrap failed to load.
- **No `100vh` without a `100dvh` companion.** Stylelint warns, because Safari's
  collapsing toolbar makes `100vh` overflow on iPhone and in iPad Split View.
- **`-webkit-*` prefixes are kept.** `property-no-vendor-prefix` is off: those
  prefixes are load-bearing on iOS and iPadOS, not legacy.

## Git hooks

[pre-commit](https://pre-commit.com/) catches ruff and pytest failures before CI does.
It needs the Python 3.14 virtual environment from [Clone and install](#clone-and-install),
including the `dev` extra and access to the private `gillbates-*` packages. An older
system Python cannot install the project. With the environment activated, run once:

```bash
pre-commit install
```

| When         | What runs                                                           |
| ------------ | ------------------------------------------------------------------- |
| `git commit` | `ruff check --fix`, then `ruff format`, on the staged Python files   |
| `git push`   | `pytest -q`, the whole Python suite                                 |

The hooks use `ruff` and `pytest` from `PATH`, so commit and push from a shell with the
virtual environment activated.

The commit hooks rewrite files: `ruff check --fix` applies safe fixes only, and `ruff format`
reformats. A commit stops when a hook changed a file or a finding remains. pre-commit does
not stage the changes, so review them, `git add` the files and commit again.

## Browser audit (ui-lint)

`tools/ui-lint` drives the running app through Playwright and reports layout,
accessibility, contrast and iOS/iPadOS problems. It needs a live server, so it is a
local pre-release check rather than part of the PR gate:

```bash
npm run ui-lint:install   # once: installs Playwright + Chromium, WebKit and Firefox
python run.py &           # the app must be reachable
npm run ui-lint
```

It audits six device profiles, chosen around the breakpoint in
`app/static/style.css` where the desktop jobs table gives way to the mobile feed —
`@media (max-width: 1024px)` for any pointer, plus
`(max-width: 1366px) and (pointer: coarse)` so every touch iPad up to a 12.9" Pro
in landscape gets the feed:

| Profile            | Device                | Width  | Engine   | Layout                       |
| ------------------ | --------------------- | ------ | -------- | ---------------------------- |
| `desktop`          | —                     | 1440px | Chromium | desktop table                |
| `mobile`           | iPhone 13             | 390px  | WebKit   | feed                         |
| `tablet`           | iPad Mini             | 768px  | WebKit   | feed                         |
| `tablet-landscape` | iPad Mini landscape   | 1024px | WebKit   | feed (width breakpoint edge) |
| `tablet-wide`      | iPad Pro 11 landscape | 1194px | WebKit   | feed via coarse-pointer rule |
| `desktop-firefox`  | —                     | 1440px | Firefox  | desktop table                |

Form factor and touch stay separate axes in the runner. `isMobile` (which DOM
renders) keys off width *and* touch — a touch iPad past 1024px still gets the feed,
a hypothetical non-touch window that wide would not. `isTouch` (44px hit areas,
Safari's viewport quirks) keys off touch alone, and `isPhone` gates the pixel
contracts written against 390px.

`desktop-firefox` holds the viewport identical to `desktop` and varies only the
engine, so anything it finds is a Gecko difference rather than a layout one. An
engine that is not installed is skipped with the reason instead of failing the
run; those views report `SKIP`, never `PASS`. That tolerance applies only to the
default. Once `UI_LINT_BROWSERS` names an engine, a launch failure of that engine
makes the run exit non-zero, because coverage that was asked for did not happen.

Beyond the layout checks, each view runs the axe-core WCAG 2.1 A/AA ruleset,
records cumulative layout shift (Chromium only — WebKit and Firefox report
`unsupported`, never a zero), and gets a weighted health score out of 100.

| Variable                      | Default      | Effect                                                  |
| ----------------------------- | ------------ | ------------------------------------------------------- |
| `UI_LINT_BROWSERS`            | all three    | which engines run, comma-separated                      |
| `UI_LINT_BROWSER_CONCURRENCY` | engine count | engines audited in parallel                             |
| `UI_LINT_DEVICE_CONCURRENCY`  | 2            | pages in flight per engine                              |
| `UI_LINT_AXE`                 | 1            | set to 0 to skip the accessibility pass                 |
| `UI_LINT_AXE_FAIL_ON`         | `critical`   | `serious` widens the gate, `none` makes axe report-only |
| `UI_LINT_HEALTH_MIN`          | 0 (off)      | fail a view scoring below this                          |
| `UI_LINT_HEALTH_GATE`         | 0 (off)      | fail on critical UX or blocking axe findings            |

Both health knobs are off by default: the score is new, and turning it into a
gate before the baseline is agreed would only teach everyone to set it back to
zero.

Results land in `results.json` under the output directory the run prints, and the
process exits non-zero when any hard failure is found or an explicitly named
engine could not be launched.

## Code style

- Python: type-annotated, `from __future__ import annotations` where the codebase uses
  it, docstrings that explain *why* a design choice was made, not just *what* the code
  does
- No native browser dialogs (`confirm`/`alert`/`prompt`) — use the shared
  `confirmModal()` in `app/static/js/confirm.js`
- New settings keys go through the allow-list in `app/utils/db.py`
  (`_SETTINGS_DEFAULTS`, `_SETTINGS_TYPES`), never accepted unchecked

## Building the Docker image locally

The private `gillbates-*` packages come from `Gill-Bates/python-libraries` and are built first
into prebuilt wheels (`docker/Dockerfile.wheels`), which the image build then installs as the
named build context `wheels`; the CI pipeline does the same once per run. Export
`RELEASE_TOKEN` with a GitHub token that can read that repository; the wheel build reads it as a
BuildKit secret, and `tools/docker-build.sh` runs both steps. A plain
`docker build -f docker/Dockerfile .` without the `wheels` context fails at the install step.

```bash
tools/docker-build.sh -t fetchly:dev
```

The script resolves the newest BtbN FFmpeg autobuild (`FFMPEG_RELEASE_URL`, a
required build argument) and the current Essentia master commit
(`ESSENTIA_REF`) once, then runs `docker build -f docker/Dockerfile` with them.
Further arguments go to `docker build`.

The Dockerfile is multi-stage; expect a longer build on the first run while the
`ffmpeg` and `essentia` stages compile. That applies on amd64 as much as on
arm64: essentia is built from source on both, so that a multi-arch release
ships the same version of it everywhere rather than a PyPI wheel on one
architecture and a source build on the other. Upstream publishes no
linux/aarch64 wheel at all, which is why there is no version to take instead.
Essentia follows upstream master (see [Essentia Build](essentia.md)).

Local builds do not pin every input: ffmpeg, deno, and yt-dlp resolve to the newest available
versions when their layers run. The Python base is pinned by digest in `docker/Dockerfile`, which
`docker/Dockerfile.wheels` shares, and the Python dependencies install from `uv.lock` with hashes. A release must resolve mutable
inputs once, because
its two architecture jobs run on separate runners and would each resolve
"newest" for themselves, so `.github/workflows/docker-build.yml` resolves every
one of those once — the base image digest from `docker/Dockerfile`, ffmpeg to an
immutable dated BtbN release, WaveSurfer to its newest npm release — and passes the same values to both builds. Before the
manifest is published it compares every version present in the two finished
images and refuses to push an index whose halves disagree.

## Project layout

```text
app/
├── main.py              # FastAPI app, lifespan, background tasks
├── routes/               # One module per route family
├── workers/              # Download/transcode worker, BPM analysis process pool
├── audio/                # Tempo detection cascade, analysis cache, naming
├── runtime/              # Resource sizing and semaphores, Gunicorn logger
├── auth/                 # Sessions, admin credentials, rate limiting
├── integrations/lalal/   # Lalal.ai product rules (client: gillbates-lalal-ai)
├── utils/                # Focused single-purpose helpers
│   └── db.py             # SQLite schema, settings, queries
├── templates/             # Jinja2 templates
└── static/                # CSS, JS, vendored assets
middleware/
└── csrf.py                # Double-submit CSRF middleware
tests/
├── test_*.py               # pytest, one file per module under test
└── js/*.test.mjs            # front-end contract tests
```

See [Architecture](architecture.md) for how these pieces fit together.

## Where to next

<div class="grid cards" markdown>

-   :material-sitemap:{ .lg .middle } **How it fits together**

    ---

    [:octicons-arrow-right-24: Architecture](architecture.md)

-   :material-source-pull:{ .lg .middle } **Submitting changes**

    ---

    [:octicons-arrow-right-24: Contributing](contributing.md)

</div>
