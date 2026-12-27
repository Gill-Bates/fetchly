<!-- Parent: ../AGENTS.md -->

# docker/ — Container Runtime Configuration

**Purpose:** Dockerfile, compose template, entrypoint script and APT preferences for building and running fetchly in containers.

## Key Files

| File | Purpose |
| --- | --- |
| `Dockerfile` | Stages `librespeed`, `ffmpeg`, `essentia`, `wheels` (an empty default for the named build context of the same name), `uv`, `requirements`, `builder`, `runtime`; `Dockerfile.wheels` builds the private wheels beforehand. The `librespeed`, `requirements`, `ffmpeg`, `essentia`, `builder` and `runtime` stages share the digest-pinned `ARG PYTHON_BASE`, which `Dockerfile.wheels` repeats (`tests/test_private_wheels.py` keeps both equal); `ARG UV_IMAGE` pins uv 0.14.0 by digest. `ARG VCS_REF` (default `dev`) is declared globally and redeclared in `runtime`, which writes it to `/app/BUILD_INFO` (read by `app/utils/version.py`); CI passes `github.sha`. `ARG APP_VERSION` (default `dev`) and `ARG BUILD_DATE` (default `unknown`) are declared at the end of `runtime` and only feed the OCI `LABEL`s (version, revision from `VCS_REF`, created, plus title/description/source/licenses); they stay late so they invalidate no expensive layer, and `APT_CACHE_DATE` stays separate because CI passes a date-only value for cache sharing. `BUILD_INFO` is generated in the image, not copied from the build context. |
| `entrypoint.sh` | Startup: resolves `TORCH_HOME`, enforces `WORKERS=1`, creates the required directories, fails with the host `chown` command when one is not writable, then `exec`s Gunicorn (the image's `USER appuser` is the only user; no `gosu`, no chown) |
| `build-essentia.sh` | Builds the CPU-only essentia wheel from upstream master (`ESSENTIA_REF` pins the commit; `FFTW_VERSION`/`FFTW_MD5` the newest stable FFTW 3.x, resolved from fftw.org when unset and MD5-checked; `build-essentia.sh resolve-fftw` prints them; `TARGETARCH` selects amd64/arm64), run by the `essentia` stage |
| `Dockerfile.wheels` | Builds the private `gillbates-*` wheels once per run and architecture from the commits in `uv.lock` on the same digest-pinned base as `Dockerfile` (BuildKit secret `python_libraries_token`, `git`, compiler), fetches the shared checker at the single pin `SHARED_CHECKER_COMMIT`, checks the wheels with it in the same `RUN`, seals `SHA256SUMS` and exports `wheels/`, `checker/` and `SHA256SUMS` (`--target export --output type=local,dest=DIR`). Its allowlist context is `Dockerfile.wheels.dockerignore`. `wheels.yml` runs it per architecture; `tools/docker-build.sh` runs it locally |
| `checker/check_private_packages.py` (in the wheel artifact, not in this repository) | Shared allowlist for the private `gillbates-*` packages (`wheels DIR` in `Dockerfile.wheels`, `tree SITE_PACKAGES` in CI against the image ID): compiled modules, re-export stubs, `py.typed`, the declared license files and the flag SVGs only; every package must ship the licenses its `METADATA` declares, and the bundled flag license must equal its dist-info copy. Unknown files fail it. Stripping requirements and supported options belong to the pinned producer checker; current invocations use its default checks, not `--require-stripped`. |
| `check_private_imports.py` | Fetchly consumer smoke: discovers native modules through unchanged `tools.private_wheels.native_modules`, excludes only unused optional auth modules and imports every other native module. CI mounts the consumer and helper read-only and runs them against the recorded image ID with no network. |
| `essentia_check.py` | Functional check of the essentia build (mirrors `app/audio/bpm.py`), run in the `essentia` and `runtime` stages and in CI |
| `docker-compose.yml` | Example service: image, port mapping, environment, volume, log rotation, `no-new-privileges` |
| `README_DOCKER.md` | Docker Hub overview: short, plain Markdown, absolute HTTPS URLs only (no inline HTML, no relative links) |
| `apt-no-distro-media.pref` | APT preferences, copied to `/etc/apt/preferences.d/no-distro-media` in the `ffmpeg`, `essentia` and `runtime` stages |

## For AI Agents

### Working on the Docker Build
- **Build context is the repo root, and the Dockerfile is not there:**
  ```bash
  tools/docker-build.sh -t fetchly:local   # resolves FFMPEG_RELEASE_URL, ESSENTIA_REF and FFTW_VERSION/FFTW_MD5, then runs docker build
  ```
- **Stages:**
  - `ffmpeg` — fetches a static FFmpeg/FFprobe build from the BtbN FFmpeg-Builds release named by the required build arg `FFMPEG_RELEASE_URL` (no default: the rolling `latest` release no longer exists; the release workflow and `setup.conf` pass the newest `autobuild-*`). FFmpeg does **not** come from `apt-get`.
  - `essentia` — builds a CPU-only essentia wheel with `build-essentia.sh` from upstream master; CI resolves it once per release and passes `ESSENTIA_REF` (and the newest stable FFTW as `FFTW_VERSION`/`FFTW_MD5`) so both architectures match because upstream publishes no `linux/aarch64` wheel. `essentia_check.py` is the functional check run in this stage, in `runtime` and in CI.
  - Upstream's `build_3rdparty_static_debian.sh` and `build_fftw3.sh` are not run: the first builds onnxruntime with CUDA, the second downloads over unchecked HTTP. FFTW's published MD5 only catches corrupted downloads. Do not widen the library allowlist in `essentia_check.py` without a reason.
  - `wheels` — an empty `FROM scratch` default. The real content is the named build context `wheels` (`--build-context wheels=DIR`): the checked wheels CI built once for this architecture, produced by `Dockerfile.wheels` (see its row above). The image build holds no git, token or compiler for them, and CI re-checks the finished image (`check_private_packages.py tree`, `docker/check_private_imports.py`). Without the context the install step fails. The root `AGENTS.md` defines the artifact and scan contract.
  - `librespeed` — downloads the upstream `librespeed-cli` release, pinned by version and per-architecture SHA-256 (`gillbates-speedtest` needs `--json-stream`, which the Debian package predates); the runtime stage copies the binary to `/usr/local/bin` with its license.
  - `requirements` — runs the digest-pinned uv (not copied on) to export `uv.lock` into `public.txt` and `torch.txt`; essentia and the gillbates packages are not exported.
  - `builder` — installs `public.txt` and then `torch.txt` (`--require-hashes --only-binary :all: --no-deps`), the locally built essentia wheel and the verified `wheels` context (`private_wheels.py wheels`, `--no-deps`), then `pip check`; builds the virtualenv, installs yt-dlp / yt-dlp-ejs / Deno at the versions passed in, and fetches WaveSurfer (unpinned `@latest`) — see "Fetching WaveSurfer" below.
  - `runtime` — installs the few runtime apt packages, copies `ffmpeg`/`ffprobe`, the `/venv`, `deno` and the application source
- **Adding a Python dependency:** add it to `pyproject.toml`, then run `uvx uv@0.14.0 lock` and commit `uv.lock`; the image installs only what the lock exports, so a stale lock fails the CI gate. yt-dlp and yt-dlp-ejs stay out of the lock and install unpinned at build time.
- **torch and torchaudio** are the only packages installed from `TORCH_CPU_INDEX`, with the exact `+cpu` versions and hashes of `uv.lock` in their own `--index-url` step with `--no-deps`, so that index is never merged into PyPI's namespace for the rest of the manifest — it is not a torch-only host, it also serves `jinja2`, `numpy`, `sympy`, `filelock`, `fsspec` and `setuptools`. Their own dependencies come from PyPI with everything else, and the stage asserts `torch.version.cuda is None` afterwards. `pyproject.toml` expresses the same split for resolvers: `[[tool.uv.index]] pytorch-cpu` is `explicit = true` and `[tool.uv.sources]` binds those two names to it, which is why `torchaudio` is listed in `[project.dependencies]` although nothing imports it — a source binding does not reach a purely transitive dependency.
- **Adding a system package:** extend the `apt-get install` line in the `runtime` stage
- **`APT_CACHE_DATE`** is declared globally *and* redeclared inside `ffmpeg`, `builder` and `runtime`. A global `ARG` is invisible to a stage that does not redeclare it, so a new apt layer must carry its own `ARG APT_CACHE_DATE` line or the value passed with `--build-arg` reaches nothing and `apt-get upgrade` becomes a permanent cache hit. The `essentia` stage deliberately stays out: nothing it installs ships, and keying it on a daily value would recompile essentia and its static 3rd-party chain on every release. The release workflow passes one date for both architectures.
- **`apt-get update`, `apt-get upgrade -y`, install and cleanup stay in one `RUN`** per stage — splitting them reintroduces the stale-index problem the cache buster exists to avoid.
- **yt-dlp:** deliberately unpinned and absent from `pyproject.toml`; the version is supplied by `ARG YTDLP_VERSION` at build time as a **bare version** (`2026.1.1`), not a specifier — the Dockerfile builds the `==` itself and rejects a value that already carries one

### Private-Package Smoke
`check_private_imports.py` excludes exactly `gillbates_auth_toolkit.login_code_mail` and `gillbates_auth_toolkit.passkeys`, whose unused optional extras Fetchly does not install. Every other discovered native module must load, including `passkey_data` and `relying_party`; do not broaden this to prefixes or suppress required-module failures. An empty or optional-only tree fails. `tests/test_private_wheels.py` owns these consumer contracts.

Keep `tools/private_wheels.py` byte-identical to the shared helper and never edit it here. Its `imports` command remains exhaustive; consumer exclusions belong only in `check_private_imports.py`, not in the producer wheel/tree allowlist. `.github/workflows/docker-build.yml` mounts the consumer at `/check/check_private_imports.py` and the helper at `/check/tools/private_wheels.py`, both read-only, and invokes the consumer with the recorded image ID and `--network none`.

### Fetching WaveSurfer

**Fetched unpinned at build time ("latest is greatest").**
The `builder` stage `ADD`s `https://unpkg.com/wavesurfer.js@latest/package.json`
to resolve the current version, then `curl`s that version's
`dist/wavesurfer.esm.js` and `dist/plugins/regions.esm.js` into `/wavesurfer/`
and writes the resolved version to `/wavesurfer/version`. The `runtime` stage
copies the fetched `dist/` into
`app/static/vendor/wavesurfer/dist/` (the path `trim.js` imports, unchanged)
with `COPY --from=builder`, and copies `/wavesurfer/version` to
`/app/.wavesurfer_version`. `entrypoint.sh` reads that file at container start
and exports `WAVESURFER_VERSION` for `app/utils/version.py`'s
`get_wavesurfer_version()`, so the Settings → System tile reports the version
the build actually fetched.

- **No bundle is committed.** `app/static/vendor/wavesurfer/` is gitignored and
  exists only in the image, where the `runtime` stage copies the fetched `dist/`
  into it. A plain checkout has no waveform bundle and no version marker, so
  trimming does not work there and `get_wavesurfer_version()` reports
  `unavailable`; run fetchly from the image.
- **Accepted security trade-off.** The fetched bundle is same-origin
  JavaScript served under `script-src 'self'`, pulled over TLS from unpkg with
  no checksum. A compromised or tampered upstream `@latest` release would be a
  full XSS in the admin context. This was deliberately re-enabled over the
  previous git-vendored, pinned design: the project wants upstream fixes to
  reach a plain rebuild without a manual bump, and accepts the reintroduced
  trust surface. essentia follows upstream master too (one `ESSENTIA_REF` per release).
- **CSP uses a per-request nonce, not a fixed hash.** Because the fetched
  version — and the shadow-DOM stylesheet it injects, which interpolates the
  waveform height — changes over time, a hard-coded `style-src` hash would
  drift and block the trim view's stylesheet. `app/main.py::build_csp()` emits
  `style-src 'self' 'nonce-<per-request>'`; `base.html` exposes the same nonce
  as `data-wavesurfer-csp-nonce`, and `trim.js` passes it to
  `WaveSurfer.create({ cspNonce })`, which stamps it onto the injected
  `<style>`. This admits exactly that one sheet without `'unsafe-inline'` and
  tracks any version automatically. `tests/test_csp_wavesurfer.py` guards the
  nonce directive, that it is fresh per response, and that the rendered page
  and the header carry the same value.
- **Component gate:** the build retains the resolved npm identity, source URL and SHA-256 of
  both fetched bundles in `/usr/share/fetchly/components/wavesurfer.json`, outside the served tree.
  `release-components.py` verifies those bytes from the recorded image ID and creates an npm
  CycloneDX SBOM. The separate Trivy SBOM scan must list that exact identity; malformed or missing
  coverage fails closed, and fixable HIGH/CRITICAL findings block using `.trivyignore` expiry policy.
  This npm gate is separate from the native Go component gate below.
- **Version argument:** the release workflow resolves the newest version once in the
  `meta` job and passes it as `--build-arg WAVESURFER_VERSION=<x.y.z>`, so both
  architectures fetch the same one; without the argument the default is `latest`.
  Pass a specific version to hold a release. The `regions` plugin API
  used in `app/static/js/trim.js` is the thing to re-verify across a major bump.

### Native Go Component Gate

- The `librespeed` stage records the binary's own release version, verified archive SHA-256,
  source URL, architecture and shipped binary SHA-256 in
  `/usr/share/fetchly/components/librespeed.json`. Do not infer a release from a build argument alone.
- `.github/scripts/release-native.py prepare --image-id ID --output DIR --upx UPX --go GO`
  extracts that record and binary from the recorded local image, checks the shipped hash, and
  decompresses only a temporary copy. UPX and Go must be verified tooling supplied by the caller;
  neither enters the runtime image. Embedded Go build information supplies the standard-library
  and dependency versions; the record supplies the binary-verified LibreSpeed release where upstream
  embeds its own module as `(devel)`. Missing identities, replacements and wrong platforms fail closed.
- Run `scan --image-id ID --output DIR --trivy TRIVY --cache-dir CACHE`, then
  `evaluate --image-id ID --output DIR --ignorefile .trivyignore` before saving the checked image.
  Keep DIR and CACHE outside the checkout. The complete JSON, scanner log, completion record,
  compressed/uncompressed hashes, embedded inventory and CycloneDX input are retained in DIR.
  Evaluation requires every embedded identity in the `gobinary` feed result and applies the shared
  fixable HIGH/CRITICAL and expiring-ignore policy. Upload DIR on success and failure.
- This gate covers librespeed-cli and its embedded Go libraries through Trivy's Go vulnerability
  feeds. It does not cover FFmpeg/FFprobe's static dependency chain, Essentia/FFTW or Deno;
  a clean native Go result is not complete native-image coverage.

### Working on the Entrypoint
- **`WORKERS` is fixed at 1 and enforced, not merely defaulted.** The job queue *and* the SSE subscriber registry live in process memory with no cross-process coordination. A second Gunicorn worker means the same job processed twice and clients subscribed to a process that never sees their job's events — a correctness failure, not a throughput trade-off. CPU parallelism comes from the governor's semaphores instead.
- **No root start, no ownership changes.** The image declares `USER appuser` (UID 1000) and the entrypoint never chowns or chmods anything. `DATA_DIR` and `TORCH_HOME` are still validated (`validate_managed_dir` rejects relative paths, protected system paths and their descendants, including paths reached through symlinks; `/var/lib/fetchly` is an explicit custom-data exception; the `jobs` and `cookies` paths are checked separately). `REQUIRED_DIRS` holds `${DATA_DIR}`, `${DATA_DIR}/jobs`, `${DATA_DIR}/cookies` and `TORCH_HOME` itself, not its parent.
- **Unwritable directory:** `bootstrap()` creates missing entries and, if any is not writable, `report_unwritable` logs the directories with owner and mode, prints `sudo chown -R <uid>:<gid> <host path of DATA_DIR>` (and the `./data` form for the shipped Compose file) and exits 1. Docker's `create_host_path` makes a missing bind-mount directory `root:root` with no owner option, so this is the expected first-start path for a fresh `./data`. A new named volume inherits the image's UID 1000 ownership of `/app/data`.
- **Startup sequence:** resolve `TORCH_HOME` (stored under `DATA_DIR` so the ~81 MB beat-this checkpoint survives a container recreate) and `WAVESURFER_VERSION` (read from `/app/.wavesurfer_version`, written by the `builder` stage from the fetched version and copied in by the `runtime` stage — see "Fetching WaveSurfer" above) → validate managed paths → create required directories and check they are writable → `exec gunicorn app.main:app --workers "$WORKERS" --worker-class uvicorn_worker.UvicornWorker --logger-class app.runtime.gunicorn_logging.FetchlyGunicornLogger`
- **No admin account is created** at startup, and **no separate worker process is spawned** — the worker runs inside the app process
- **Database setup** happens in the FastAPI lifespan hook, not in the entrypoint
- **Graceful shutdown:** `GRACEFUL_TIMEOUT` bounds how long Gunicorn waits for the lifespan shutdown (stop workers, WAL checkpoint, close SQLite). It must stay below the orchestrator's kill grace period — compose sets `stop_grace_period: 20s` — so the checkpoint actually completes.
- **Logging:** stdout/stderr

### Working on Docker Compose
- **Volume:** `./data:/app/data` — database, per-job directories under `jobs/`, cookie jars, caches
- **Required:** `FETCHLY_SECRET_KEY`; compose fails fast with `:?required` if it is unset
- **Variables it reads:** `FETCHLY_TAG`, `FETCHLY_BIND`, `FETCHLY_PORT`, `FETCHLY_SECRET_KEY`, `LOG_LEVEL`, `TIMEOUT`, `FORWARDED_ALLOW_IPS` (default `127.0.0.1,::1`; name the proxy's address when it is not on loopback). `TZ` is pinned to `Etc/UTC`: the app works in UTC and the browser localizes
- **Port publishing:** `"${FETCHLY_BIND:-127.0.0.1}:${FETCHLY_PORT:-8000}:8000"`. The host address is not optional decoration — without it Docker publishes on every interface, and a fresh install has no admin account. Keep any new example loopback-first.
- **Restart policy:** `restart: always`
- **Hardening:** `security_opt: no-new-privileges:true`, json-file logging capped at 50m x 5, and `cap_drop: [ALL]` with nothing added back: the container never runs as root, so it needs no `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETUID` or `SETGID`. The `./data` bind mount must be writable by UID 1000 (`sudo chown -R 1000:1000 ./data`); the entrypoint prints that command when it is not.
### Health Check
Defined in the **Dockerfile**, not in compose:

```
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3
  CMD python -c "... urlopen('http://127.0.0.1:' + PORT + '/health', timeout=2)" || exit 1
```

The endpoint is `/health`. There is no `/api/ping`.

## Dependencies

### Internal
- `/pyproject.toml` — dependency source, also copied into the image so `app/utils/version.py` can read the version at runtime
- `/app/`, `/middleware/` — application source; `/run.py` and the `AGENTS.md` files stay out of the image
- `/CHANGELOG.md` — copied in so the UI can render it
- `/tools/private_wheels.py` — the only file of `tools/` the `.dockerignore` lets into the context; the builder runs it to check the wheels against `uv.lock`.

### External
- **Base image:** `python:3.14-slim` (overridable via `ARG PYTHON_BASE`)
- **FFmpeg:** static build from BtbN/FFmpeg-Builds
- **Deno:** installed in the builder for yt-dlp-ejs
- **Registry:** Docker Hub. Compose pulls `giiibates/fetchly:${FETCHLY_TAG:-latest}`; the release workflow pushes to `${DOCKERHUB_USERNAME}/fetchly`.
- **Retention:** Preserve version tags, the current candidate, rollback graphs and their associated attestations. `cleanup-arch-tags` removes only declared architecture fragments, including after partial publication. After a successful GitHub Release, the separate `prune-registry` job previews and deletes attributable superseded same-version candidates and unreferenced replaced manifests; no release depends on that job.
- **Replaced objects:** `prune_replaced.py` accepts only the current run's typed promotion intent. Complete retained-tag, nested-manifest, rollback and associated-artifact discovery precedes deletion and is repeated before each delete. Incomplete discovery fails cleanup without authorizing a broad untagged sweep; partial deletion errors remain visible and can be retried. External writers racing the last check are not excluded by a registry compare-and-swap operation.
- **Cleanup recovery:** Persist the validated target plan as `registry-cleanup-checkpoint` before the first deletion. A retry restores this same-run artifact, checks its promotion identity and revalidates protected references; it does not add new deletion targets. Missing current or rollback references, unavailable artifact discovery and failed checkpoint storage stop cleanup. Attempt-qualified result artifacts preserve partial outcomes.
- **Tokens:** Use the same owner-approved `DOCKERHUB_TOKEN` for registry reads, image and candidate publication, attestation pushes, promotion, fragment cleanup and post-release pruning. Do not introduce a separate deletion token or rotate secrets. These duties are not live evidence of Docker Hub API behavior.

## Manual

### Building Locally
```bash
tools/docker-build.sh -t fetchly:dev   # needs RELEASE_TOKEN, curl, git, python3; builds the wheels first
```

### Running the Container
```bash
docker run -it \
  -p 8000:8000 \
  -v fetchly-data:/app/data \
  -e FETCHLY_SECRET_KEY="$(openssl rand -base64 32)" \
  giiibates/fetchly:latest
```

### Using Docker Compose
```bash
# .env
FETCHLY_SECRET_KEY=...        # openssl rand -base64 32

docker compose -f docker/docker-compose.yml up -d
docker compose -f docker/docker-compose.yml logs -f fetchly
```

### Multi-Architecture Images
Same-version promotion may replace only the version identity recorded before candidate publication, never an unexpected concurrent digest. The candidate records the replaced index and nested manifest identities before the first overwrite; those annotations survive partial promotion and retries. `release_publish.py promote --cleanup-intent FILE` exports the current-run evidence consumed by the post-release cleanup contract above. GitHub Release replacement stages and verifies current report bytes before removing the previous published release; interrupted publication retains a verified draft for retry.

`.github/workflows/docker-build.yml` builds `linux/amd64` and `linux/arm64` with buildx. It produces the private wheels once per architecture; each image build downloads that architecture's `wheels-<arch>` artifact of the same run and never rebuilds it. Release publishing is `.github/scripts/release_publish.py`: `push` re-checks the recorded image ID and records the digest from the push output; `assemble` verifies the index from the matrix platforms' digest files with a dry run; `publish` writes and verifies a run-specific candidate, leaving consumer tags unchanged. The `attest` job attaches provenance to the candidate index digest and an SBOM attestation to each platform digest. Only after every attestation succeeds does `promote` reconcile consumer tags from fresh registry state: it keeps an equal version tag, replaces only its recorded pre-write digest, and moves `latest` only when the release is eligible and the alias matches the recorded state. It also verifies the recorded rollback index and its children. Fragment cleanup runs even after partial publication and deletes only declared architecture tags; the GitHub Release requires successful promotion, attestation and cleanup. Retained release graphs remain available under the cleanup contract above. The Trivy report is complete (`TRIVY_IGNOREFILE: /dev/null`, `list-all-pkgs`); `.github/scripts/trivy_report.py` derives the verdict and the release notes quote its verdict line. Both architectures install from the one `uv.lock`, so the published images carry identical versions; the Python base digest comes from `docker/Dockerfile`.

Both jobs run on native runner images with concrete labels: `ubuntu-26.04` for amd64 and `ubuntu-26.04-arm` for arm64, the same Ubuntu version for both; the host only supplies Docker and buildx.

**Build cache:** `.github/scripts/release-build-image.sh` imports `${DOCKERHUB_USERNAME}/fetchly:buildcache-<arch>` with `--cache-from`. It does not export a registry cache or call `.github/scripts/scan_cache_layers.py`; do not describe either as a current release gate. Cache reuse depends on matching build inputs, including the Python base digest and `ESSENTIA_REF`/`FFTW_*`. Keep private sources out of shipped layers, and remove any cloned checkout in the same `RUN` that creates it, as `build-essentia.sh` does with `/src/essentia`.

### Troubleshooting Container Startup
```bash
docker logs <container>        # the entrypoint reports what it refused to do
```
- **Exits immediately:** missing `FETCHLY_SECRET_KEY`, unwritable `/app/data`, or `WORKERS` set to something other than 1
- **Unhealthy:** `/health` not answering — check the app logs, not the health check
- **Reset the database:** `rm data/jobs.db` (the file is `jobs.db`, under `DATA_DIR`), then restart

### Customizing the Image
```dockerfile
# Extra system package — runtime stage:
RUN apt-get install -y --no-install-recommends my-new-package
```
Change the base with `--build-arg PYTHON_BASE=...`; it must stay a Python 3.14 Debian image.

---

**Last Updated:** 2026-12-25\
**Base Image:** `python:3.14-slim`  
**Stages:** librespeed, ffmpeg, essentia, wheels, uv, requirements, builder, runtime\
**Platforms:** linux/amd64, linux/arm64  
**Health Endpoint:** `/health` (defined in the Dockerfile)
