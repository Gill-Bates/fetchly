# Development Setup

Setting up fetchly for local development, outside the container.

## Requirements

| Requirement             | Notes                                                          |
| ----------------------- | -------------------------------------------------------------- |
| Linux                   | Host-stats and process handling are Linux-first                |
| Python 3.14             | `python3.14-venv`, `python3.14-dev`                            |
| `ffmpeg`                | On `PATH`                                                      |
| `git`                   | For version metadata                                           |
| `uv` / `uvx`            | Install [uv](https://docs.astral.sh/uv/getting-started/installation/); the commands below use its `uvx` launcher |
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

The first `pip install` takes the exact `torch` and `torchaudio` versions from
`uv.lock` and installs them from the CPU index alone. The second one then sees both
as satisfied and takes everything else from PyPI. The last command fails when a CUDA
build slipped in.

The `gillbates-*` dependencies are compiled packages from the private
`Gill-Bates/python-libraries` repository. The `pip install` above needs GitHub read
access to it (a git credential helper or SSH-rewritten URL).

`pyproject.toml` lists the dependencies and `uv.lock` pins them. To add or raise one,
edit `pyproject.toml`, run `uvx uv@0.14.0 lock`, and commit both files.

## Run it

```bash
export FETCHLY_SECRET_KEY="$(openssl rand -base64 32)"
export LOG_LEVEL=debug
export UVICORN_RELOAD=1

python run.py
```

`UVICORN_RELOAD=1` restarts on code changes in `app/` and `middleware/`. The server
listens on `127.0.0.1:8000`; set `HOST` and `PORT` to change that.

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

`npm test` needs the `tools/ui-lint` packages installed; without them it fails with
`ERR_MODULE_NOT_FOUND`.

## Linting

Linters:

| Target       | Config                            | Run with           |
| ------------ | --------------------------------- | ------------------ |
| Python       | `[tool.ruff]` in `pyproject.toml` | `ruff check .` and `ruff format --check .` |
| Front-end JS | `tools/eslint.config.mjs`         | `npm run lint:js`  |
| CSS          | `tools/stylelint.config.mjs`      | `npm run lint:css` |

`npm run lint` runs both front-end linters and the source contracts
(`npm run lint:contracts`); `npm run lint:fix` applies what is safely
fixable. CI runs them on every push and on pull requests to `main` via
`.github/workflows/ci.yml`.

## Browser audit (ui-lint)

`tools/ui-lint` drives the running app through Playwright and reports layout,
accessibility, contrast and iOS/iPadOS problems. It needs a live server, so it is a
local pre-release check rather than part of the PR gate:

```bash
npm run ui-lint:install   # once: installs Playwright + Chromium, WebKit and Firefox
python run.py &           # the app must be reachable
npm run ui-lint
```

It audits desktop, iPhone, and iPad layouts, including WCAG 2.1 A/AA checks. An engine
that is not installed is reported as `SKIP`, unless `UI_LINT_BROWSERS` names it; then
the run fails.

| Variable                      | Default      | Effect                                                  |
| ----------------------------- | ------------ | ------------------------------------------------------- |
| `UI_LINT_BROWSERS`            | all three    | which engines run, comma-separated                      |
| `UI_LINT_BROWSER_CONCURRENCY` | 2 | engines audited in parallel                             |
| `UI_LINT_DEVICE_CONCURRENCY`  | 2            | pages in flight per engine                              |
| `UI_LINT_AXE`                 | 1            | set to 0 to skip the accessibility pass                 |
| `UI_LINT_AXE_FAIL_ON`         | `critical`   | `serious` widens the gate, `none` makes axe report-only |
| `UI_LINT_HEALTH_MIN`          | 0 (off)      | fail a view scoring below this                          |
| `UI_LINT_HEALTH_GATE`         | 0 (off)      | fail on critical UX or blocking axe findings            |

Results land in `results.json` under the output directory the run prints, and the
process exits non-zero when any hard failure is found or an explicitly named
engine could not be launched.

## Building the Docker image locally

Export `RELEASE_TOKEN` with a GitHub token that can read
`Gill-Bates/python-libraries`, then run:

```bash
tools/docker-build.sh -t fetchly:dev
```

The script builds the private packages, then the image; further arguments go to
`docker build`. The first build takes long because Essentia is compiled from source.

## Where to next

<div class="grid cards" markdown>

-   :material-source-pull:{ .lg .middle } **Submitting changes**

    ---

    [:octicons-arrow-right-24: Contributing](contributing.md)

</div>
