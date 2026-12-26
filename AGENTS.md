# fetchly Agent Guidance

**License:** fetchly is MPL-2.0 (`LICENSE`); the private `gillbates-*` packages are proprietary and ship only compiled.

**Purpose:** Root-level coordination guide for the fetchly self-hosted media downloader (FastAPI backend, server-rendered Jinja2 frontend). `pyproject.toml` carries the current version.

fetchly is a full-stack application that enables users to download, analyze, trim, and share media from YouTube, TikTok, Instagram, Facebook, Vimeo, Dailymotion, Reddit, X, and Twitch, plus audio from SoundCloud, Mixcloud, Bandcamp, and Apple Podcasts. The backend is FastAPI (Python 3.14) with a single-process job queue, yt-dlp media handling, BPM analysis, and Lalal.ai stem separation. The frontend is server-rendered Jinja2 plus hand-written ES modules — there is no build step and no frontend framework beyond vendored Bootstrap 5.

## Project Structure

| Directory             | Purpose                                                                                                                                                                              |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `/app/`               | FastAPI backend: routes, worker, audio analysis, database access, session handling                                                                                                   |
| `/tests/`             | Test suites: Python pytest (unittest-style classes) + Node.js `node:test` suites for UI contracts, accessibility, layout stability                                                   |
| `/tools/`             | Development tooling: ESLint/Stylelint config, source-contract checker, Playwright-based UI audit, pyproject dependency exporter                                                      |
| `/middleware/`        | Double-submit-cookie CSRF middleware                                                                                                                                                 |
| `/docker/`            | Container runtime: Dockerfile, docker-compose, entrypoint script, APT repository preferences                                                                                         |
| `/docs/`              | Zensical documentation sources (config is `zensical.toml` at the repo root)                                                                                                          |
| `/.github/workflows/` | CI/CD: PR gate (ruff, pytest, ESLint/Stylelint/contracts/`node --test`, entrypoint/Dockerfile checks incl. shellcheck, actionlint, single-manifest check), UI audit, docs deploy, docker build, release automation                   |
| `/run.py`             | Entry point for local development (uvicorn)                                                                                                                                          |

## For AI Agents

### Working on Backend Features
- **Main entry:** `/app/main.py` (FastAPI app setup, middleware stack, lifespan hooks, static/template mounting, router registration)
- **Routes module:** `/app/routes/` — `api.py` (jobs, settings, stats, watermark logo), `auth.py` (login/logout/activation key), `media.py` (download, thumbnails, audio source), `trim.py` (clip editing), `lalal.py` (stem separation), `cookies.py` (platform auth), `share.py` (share links), `events.py` (**SSE**, not WebSocket)
- **Worker system:** `/app/workers/worker.py` (in-process `queue.Queue` job processor) and `/app/workers/analysis_worker.py` (BPM/audio analysis submission)
- **Database:** `/app/utils/db.py` — raw `sqlite3` (stdlib, synchronous), hand-written SQL, `sqlite3.Row` results. No ORM, no SQLAlchemy, no Pydantic persistence models.
- **Business logic:** `/app/audio/` (BPM and audio analysis), `/app/integrations/lalal/` (Lalal.ai policy; the API client is `gillbates-lalal-ai`), `/app/runtime/governor.py` (resource limits), `/app/auth/session.py` (HMAC-signed session tokens)
- **Utilities:** `/app/utils/` (version detection, changelog rendering, host stats, watermark rendering, cookie import/validation, template filters, housekeeping)
- **Dependencies:** FastAPI, Starlette, Uvicorn, Gunicorn, yt-dlp (outside `pyproject.toml`, newest release), yt-dlp-ejs, essentia (audio features), beat-this (BPM, pulls torch), soundfile (beat-this's audio decoder), gillbates-lalal-ai (Lalal.ai API client), gillbates-geoip (GeoLite2 download and lookups for the job page's requester tile), pydantic (request validation), gillbates-shutdown-handler (signal chaining), gillbates-auth-toolkit (login honeypot), gillbates-sqlite-toolkit (connections, WAL checkpoint), gillbates-watchdog (supervises the background services), gillbates-speedtest (bandwidth measurement, needs `librespeed-cli`, which the image ships), gillbates-logging (startup banner), gillbates-github-release-checker (own version, update check), gillbates-country-flags (bundled flag SVGs)

### Working on Frontend Features
- **Static assets:** `/app/static/` — `js/` (ES modules, served as-is), `style.css` and `login.css` at the directory root, `img/`, `fonts/` (self-hosted), `vendor/` (Bootstrap 5 bundle, WaveSurfer.js)
- **Templates:** `/app/templates/` (Jinja2: `base.html`, `index.html`, `login.html`, `settings.html`, `job.html`, `share_error.html`, plus `macros/`)
- **Framework:** none. Hand-written ES modules with `import`/`export`, no bundler, no `npm run build`.
- **Real-time:** Server-Sent Events. `/app/routes/events.py` returns `text/event-stream`; `/app/static/js/events.js` consumes it with `EventSource`.

### Testing
- **Python tests:** discover `/tests/test_*.py`. pytest runs mostly unittest-style classes; use `IsolatedDbTestCase` or `WebAppTestCase` from `/tests/_support.py` for database and API setup. Tooling tests such as `test_private_wheels.py` use pytest functions with fixtures (`tmp_path`, `monkeypatch`, `capsys`); follow the owning module's pattern.
- **JavaScript tests:** `/tests/js/*.test.mjs` using `node:test` + `node:assert/strict` with the shared fake DOM in `/tests/js/helpers/fake-dom.mjs`
- **UI audit:** `/tools/ui-lint/` — a separate Playwright suite run via `npm run ui-lint`, not part of `npm test`
- **CI gate:** ruff (`ruff check` and `ruff format --check`), pytest, ESLint, Stylelint, source contracts, and `node --test` must all pass; the pytest job installs the prebuilt `gillbates-*` wheels of the `wheels` job (`.github/workflows/wheels.yml`, built once per run and architecture from `docker/Dockerfile.wheels`) and installs the public dependencies from `uv export --frozen` with `--require-hashes --only-binary :all: --no-deps`, verifies the artifact with `tools/private_wheels.py verify` and runs `pip check`; the release image builds from those same wheels and the same lock

### Common Patterns
- **Job lifecycle:** API enqueues job → governor checks resource headroom → in-process worker picks it up → status written to database → clients receive SSE updates
- **Job statuses:** `queued`, `downloading`, `processing`, `transcoding`, `analysis`, `done`, `analysis_done`, `error`, `cancelled`. The authoritative set is `_JOB_STATUSES` (a `frozenset[str]`) in `db.py`. `workers/analysis_worker.py` has a small `JobStatus(StrEnum)` covering only the analysis path (`queued`, `analysis`, `analysis_done`, `done`, `error`); it is not a complete list. There is no `active`/`completed`/`failed` status.
- **Audio analysis:** submitted to `workers/analysis_worker.py`, which runs the detector cascade in an isolated child process group (essentia `RhythmExtractor2013`, then beat-this, fused by confidence). Timeout and shutdown terminate the group, including subprocesses. Results — `bpm` and `bpm_confidence`, including a "no usable tempo" outcome — are cached by audio hash in `audio_analysis_cache`. The BPM decorates download names and is written to the served MP3's ID3 `TBPM` tag (`audio/naming.py`, `audio/tags.py`).
- **Authentication:** optional (`enable_authentication` setting). Single admin credential in the `settings` table, HMAC-SHA256 session tokens, rate-limited login, invisible honeypot anti-bot token.
- **Configuration:** runtime settings live in the `settings` table; server-level config comes from environment variables (see `docs/configuration/environment.md`, the authoritative reference)
- **Media handling:** yt-dlp for format queries, bounded metadata lookup (16 MiB stdout cap), and download; FFmpeg for conversion/trimming/watermarking
- **Package integration:** keep Fetchly's policy and lifecycle ownership in the application, using package APIs for their mechanisms. Database path repair and GeoIP reader cleanup belong to `app/utils/`; manual speedtest lease cleanup belongs to `app/runtime/`. See their `AGENTS.md` files and the existing regression owners in `tests/AGENTS.md`.

## Dependencies

### Internal
- `/app/auth/rate_limit.py` — trusted-proxy validation and client-IP resolution for rate limits
- `/middleware/csrf.py` — CSRF token generation and validation
- `app/routes/*` import `app/utils/db.py`; `app/workers/worker.py` imports `db`, `runtime.governor` and `workers.analysis_worker` but **not** `app/routes/`

### External
- **Python:** the dependency groups (`[project].dependencies`, the `dev` and `docs` extras) live only in `pyproject.toml`; see *Python and dependency policy* below. `yt-dlp` and `yt-dlp-ejs` stay outside it and follow the newest release.
- **Private packages:** `gillbates-auth-toolkit`, `-country-flags`, `-geoip`, `-github-release-checker`, `-lalal-ai`, `-logging`, `-shutdown-handler`, `-speedtest`, `-sqlite-toolkit`, `-watchdog`.
- **Frontend tooling:** ESLint, Stylelint, Playwright, @axe-core/playwright, pixelmatch, pngjs
- **Vendored in-tree:** Bootstrap 5, WaveSurfer.js (+ regions plugin)

## Python and dependency policy

- `pyproject.toml` is the authoritative manifest for the version, Python compatibility, dependencies, lint and test configuration. Do not copy package lists or versions into other files.
- **Renovate and Dependabot are out of scope.** The repository carries no `renovate.json`, `.github/dependabot.yml` or other update-bot configuration, and agents must not add one. Updating a dependency version is a deliberate manual commit.
- Fetchly runs on Python 3.14.x: `requires-python = ">=3.14,<3.15"`. Before changing the interpreter, check the Docker base, CI, the release workflow and the Ruff target together.
- `pyproject.toml` pins every direct runtime, `dev` and `docs` dependency exactly with `==`, and the private `gillbates-*` packages by release tag `gillbates-<name>-vX.Y.Z` of `Gill-Bates/python-libraries` (`#subdirectory=packages/<name>`); `tests/test_version_source.py` checks both. `uv.lock` (committed) pins the whole transitive set for both architectures, with hashes, and the commits of the private packages; CI runs `uv lock --check`. To add or update a dependency, edit `pyproject.toml`, then run `uvx uv@0.14.0 lock` and commit both files. Update declared versions deliberately. The existing tag format is checked by the manifest test.
- Installing those packages from git needs read access to the private repository: `RELEASE_TOKEN` in the wheel build only (`wheels.yml`, `tools/docker-build.sh`), a git credential helper locally. The image build never reads git: it takes the `wheels/` directory of the verified artifact as the named build context `wheels`, and a build without it fails.
- `torch` and `torchaudio` must come from the PyTorch CPU index only. `[tool.uv.sources]` binds them for `uv`; for `pip`, `--extra-index-url` alone does not guarantee CPU wheels (a newer PyPI build can win), so install the two from `--index-url https://download.pytorch.org/whl/cpu` first with the hashes of `uv.lock`, as `docker/Dockerfile` does, and check that `torch.version.cuda` is `None`.
- Essentia is the exception to the pins: the Docker build compiles upstream master on both architectures (no aarch64 wheel) and leaves the locked wheel out of its export; the `pyproject.toml` pin only serves installs outside Docker.
- Docker-managed tools (yt-dlp, yt-dlp-ejs, FFmpeg, Deno, WaveSurfer.js, Essentia master) follow their newest upstream release ("latest is greatest"), resolved once per release for architecture parity.
- `pip install -e .` is a local convenience (no console script); the container runs the copied source tree.
- Quality gates: `ruff check .`, `ruff format --check .`, `pytest -q`. Read the matching `pyproject.toml` sections (Ruff rules and ignores, pytest options, coverage) before changing exceptions, warning filters, test discovery or coverage.

## Build and release artifacts

Use the `ci-pipelines` release and Trivy gate rules for pipeline changes. Build each release
image once per target platform. Smoke-test and scan that image in the local Docker store, verify
its image ID before pushing, and build the multi-arch index from the platform digests returned by
the pushes. Attach attestations to the published digest. Use the scanner supplied by a reviewed,
SHA-pinned Trivy action, or a release CLI verified by checksum or signature. Retain the full
vulnerability report before filtering the blocking verdict. There is no scheduled scan.

Use the `python` compiled-distributions, `docker`, and `ci-pipelines` rules for `gillbates-*`.
Build the stripped Cython wheels once per run, source revision, target platform and Python ABI.
Use the locked source commit or an explicitly pinned commit for the build. Release tags name the
versions. Before export, check the expected names and versions, the wheel content allowlist,
and native ELF modules without `.symtab`, `.debug_*` or `.zdebug_*` sections. Use the producer
repository's versioned wheel and installed-tree checker. Where a local copy is still needed,
generate it from the shared source and check it for drift. Tests and the image build reuse the
same artifact for their variant and verify the exact file set and SHA-256 hashes.
Pass wheels as a named build context and scope Git credentials to the wheel builder as a BuildKit
secret. Keep private implementation sources out of all shipped layers. Check the installed
packages and native imports in the finished image on each shipped platform. Align the builder
and runtime base by digest. Use the same locked public runtime dependencies and install them
from hash-checked wheels in tests and the image.

`tools/private_wheels.py` is shared, byte-identical code: never edit it here. Keep the producer's
wheel/installed-tree allowlist separate from Fetchly's consumer smoke in
`docker/check_private_imports.py`; only the latter excludes unused optional auth modules
(the exact boundary is in `docker/AGENTS.md`). These exclusions do not relax artifact validation.


- Runner labels are concrete OS-version labels, never `-latest`: `ubuntu-26.04` for amd64 and `ubuntu-26.04-arm` for arm64, so both architectures run the same Ubuntu version. Use the newest stable label confirmed in GitHub's runner table and re-check it with each pipeline change. Changing the version means changing the workflows, the tests or scripts that mirror the label and this bullet together. actionlint labels registered in `.github/actionlint.yaml` need the maintainer's agreement and a removal note.

**Current implementation**

`ci.yml` calls `wheels.yml` and pytest installs `wheels-amd64`. `docker-build.yml` requires the
latest successful exact-SHA main push CI result through the API, without rerunning the gate.
It separately produces current-run `wheels-<arch>` for each architecture, verified on the runner with
`tools/private_wheels.py verify` before only its `wheels/` directory becomes the build context.
The wheel builder and the runtime image share one digest-pinned Python base. Essentia is a
separate native build in the image builder. The image ID is recorded right after the build and
every check uses it. `.github/scripts/release_publish.py` re-checks that ID directly before the push and
takes the platform digest from the push output (exactly one). It builds the index from the
digest files of the expected platforms (the `meta` job's matrix), verifies it with a dry run,
publishes a run-specific candidate and verifies the registry copy. After every attestation passes,
promotion keeps an equal version tag, refuses a different digest, and moves `latest` only from
the recorded alias state using a fresh registry listing. Trivy runs the checksum-verified
release installed by `.github/scripts/install-trivy.py`; the SHA-pinned action skips setup and
uses that CLI on PATH. It scans the image ID with `TRIVY_IGNOREFILE: /dev/null` and writes the
complete report, which is always uploaded; `.github/scripts/trivy_report.py` derives the
verdict (fixable CRITICAL/HIGH block, unexpired `.trivyignore` entries apply). The `attest` job
attests the index digest that `create-manifest` outputs (never a tag) and is the only job with
`id-token: write` and `attestations: write`. Release history and untagged objects are retained.
The candidate records the previous stable index before its first write, and release notes include
that exact rollback reference; promotion verifies that index and its children remain available.

The separate WaveSurfer component gate binds both fetched bundle hashes to that same image ID
before checked-image upload. Its npm SBOM scan fails on missing identity coverage and applies
the same vulnerability policy. `docker/AGENTS.md` defines its inventory and native coverage boundary.

Release credentials remain repository secrets, now and for future releases. The `release`
environment restricts tag admission; it does not store credentials. `DOCKERHUB_USERNAME` is also
a non-secret repository variable for the build identity, checked against the repository secret
before publication. Do not migrate or rotate these secrets as part of pipeline maintenance.

## Manual

### Running Locally
```bash
python run.py       # Dev server on http://127.0.0.1:8000
# Creates the SQLite database on startup (no migrations)
```

### Testing
```bash
uv run --no-sync python -m pytest  # Run all Python tests with the project interpreter
npm test                  # node --test over tests/js/*.test.mjs
npm run lint              # ESLint + Stylelint + source contracts
npm run ui-lint           # Playwright UI audit (needs: npm run ui-lint:install)
uv run --no-sync ruff check .              # Lint with the project's installed toolchain
uv run --no-sync ruff format --check .     # Format gate with the same toolchain
```

### Building & Deploying
- **Docker:** `tools/docker-build.sh -t fetchly:local` (runs `docker build -f docker/Dockerfile` with the resolved `FFMPEG_RELEASE_URL`, `ESSENTIA_REF` and `FFTW_VERSION`/`FFTW_MD5`; `RELEASE_TOKEN` must read the private `Gill-Bates/python-libraries` repository) — there is no Dockerfile at the repo root; the build context is the root
- **Git object format:** the repository uses **SHA-256** (64-hex commit IDs). `actions/checkout` must be v6.1.0/v7.0.1 or newer, because older releases initialise a SHA-1 clone and fail with `couldn't find remote ref`. Do not assume 40-hex IDs for this repository's commits; the 40-hex checks on the Essentia ref concern the SHA-1 upstream and stay.
- **Release:** tag with `vX.Y.Z` format (must match `pyproject.toml`); `.github/workflows/docker-build.yml` builds multi-arch images and pushes to Docker Hub

### Key Configuration
Authoritative reference: `docs/configuration/environment.md`. Most-used variables:

- **FETCHLY_SECRET_KEY:** required; signs session cookies and the anti-bot token. The app refuses to start without it.
- **DATA_DIR:** `data/` locally, `/app/data` in the container. Holds `jobs.db`, per-job directories under `jobs/<uuid>`, cookie jars, caches.
- **WORKERS:** **must stay at `1`.** The job queue lives in-process; a second Gunicorn worker breaks job coordination.
- **FORWARDED_ALLOW_IPS:** trusted proxy IPs/CIDRs, default `127.0.0.1,::1`
- **FETCHLY_BEHIND_HTTPS:** set to `1` behind TLS so session cookies get `Secure`
- **Public share URLs:** derived from the request plus the `public_hostname` database setting. There is no `FETCHLY_PUBLIC_URL` variable.
- **Port:** defaults to 8000; run behind a reverse proxy (Caddy, Nginx) in production

### Release Checklist
- Update `pyproject.toml` version
- Update `CHANGELOG.md` with new features/fixes
- Push commit and tag with `git tag vX.Y.Z` (the version just written to `pyproject.toml`) and `git push --tags`
- `.github/workflows/docker-build.yml` builds and pushes images to Docker Hub

---

**Last Updated:** 2026-12-25\
**Version:** see `pyproject.toml` (`[project].version`)  
**Branch:** `feature/vX.Y.Z` during development, `main` for stable releases
