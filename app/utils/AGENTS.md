<!-- Parent: ../AGENTS.md -->

# app/utils/ — Utility Modules

**Purpose:** Reusable helpers for version detection, file handling, media processing, cookie management, and platform-specific quirks.

Utilities here are imported across the app and provide a single source of truth for operations like watermark rendering, cookie validation, platform detection and public-URL construction.

## Key Files

| File | Purpose |
| --- | --- |
| `version.py` | Reads the version (`gillbates-github-release-checker`: `pyproject.toml`, then installed metadata) and the build revision from the `BUILD_INFO` file (`dev` when absent; the Dockerfile writes it from `VCS_REF`); exposes both to the UI and `/api/info`; the WaveSurfer version comes from `WAVESURFER_VERSION`, else the image's `.wavesurfer_version` file |
| `updates.py` | Checks GitHub releases (ordering and stable-tag selection from `gillbates-github-release-checker`; and BtbN ffmpeg autobuilds) for newer versions, reporting `status` and a `reason` per component; a failed lookup is cached for 15 min and retried for the failed components only; backs `/api/updates` and the Settings → System update tile |
| `boolean.py` | The accepted spellings of a textual boolean (settings, API payloads, environment) |
| `changelog.py` | Renders `CHANGELOG.md` for display (markdown → sanitized HTML) |
| `host_stats.py` | Host metrics for the Settings → System tiles: CPU, memory, uptime, storage. Reads `/proc` and the filesystem directly. |
| `watermark.py` | Watermark compositing onto video via FFmpeg |
| `watermark_logo.py` | Validates and stores server-received PNG watermark logos; SVG is rasterized client-side before upload |
| `cookie_import.py` | `convert_to_netscape()` turns pasted cookies into a Netscape jar: bare `Cookie` header, whole cURL/fetch/PowerShell request, JSON extension export, or a Netscape file (cURL is tokenized with `shlex`, including bash `$'...'` bodies; unquoted, `--url` and bare-host targets are all checked against the platform, and an undeterminable target raises "Could not determine which site this request went to..."); filtered to the platform's domains; `missing_session_cookie_hint()` explains absent login cookies |
| `cookies.py` | Per-platform cookie file locations and storage under `DATA_DIR` |
| `cookie_args.py` | yt-dlp cookie arguments for a platform's stored jar |
| `cookie_status.py` | Per-platform cookie domains and required login cookies; `analyze_cookie_file()` returns a `CookieAnalysis` (`valid`/`expired`/`invalid`/`missing`, expiry, missing login cookies); `cookie_file_is_usable()` is the yes/no used by the worker; the reported mtime is the last file modification |
| `db.py` | Raw `sqlite3` access: schema creation, connection configuration, job/settings/share-link queries (including `list_active_jobs()`), status validation |
| `duration.py` | Media duration parsing and rounding (`round_seconds`) |
| `fs.py` | Filesystem helpers: `get_data_dir()` (the `DATA_DIR` env var, else `data/` under the project root, resolved from the file location rather than the working directory), `job_dir()`/`jobs_dir()`, `resolve_within_root()`, and `exclusive_file_lock()`, a non-blocking async `flock` context manager that acquires and releases on the event-loop thread (cancellation-safe; raises `BlockingIOError` when held; used by `routes/trim.py` and `routes/lalal.py`) |
| `platform_registry.py` | The one definition of supported platforms (hosts, labels, thumbnail CDNs, yt-dlp extractors, optional cookie support); regenerates `static/js/platforms.js` |
| `platform.py` | URL detection and one path validator per registered platform |
| `platform_state.py` | Which registered platforms the administrator has switched off |
| `ytdlp.py` | Closing arguments of every yt-dlp call on a user URL: platform-only extractors, livestream rejection, rewriting or resolving links only the generic extractor understood |
| `media_info.py` | Platform-neutral yt-dlp metadata lookup with a 16 MiB stdout byte cap; derives `media_types` from the formats; raises `AuthRequiredError` for login-gated or private sources (`worker.auth_required_message()` turns it into the user text) |
| `youtube.py` | YouTube URL validation and normalization |
| `public_url.py` | `normalize_public_hostname()` and `build_public_base_url(request, public_hostname)` for share links |
| `geoip.py` | Resolves a job's stored `client_ip` into country/city/ASN for the job detail page's "requester" tile; download and lookups come from `gillbates-geoip`, with the databases cached under `DATA_DIR/geolite2` from a third-party mirror; display-only (no auth decision), and the download has no authenticated integrity check — only a parse check (the mmdb check is a sanity check) |
| `template_filters.py` | Custom Jinja2 filters registered in `main.py` |
| `assets.py` | `asset_url()` (the Jinja global that content-hashes `/static` URLs) and `VersionedStaticFiles` (the matching `Cache-Control` policy) |
| `banner.py` | Startup ASCII banner rendered by `gillbates-logging` with `release_repo="Gill-Bates/fetchly"`, enabling its bounded release notice after the banner; `print_banner_once` deduplicates it. The settings checker keeps its separate tag-based contract. |
| `housekeeping.py` | Retention and orphan sweeps plus thumbnail and watermark caches (7-day TTL; cache cleanup ages entries with `lstat`, so dangling symlinks are removed). For each expired candidate, `cleanup_expired_jobs()` rechecks terminal status and age under `BEGIN IMMEDIATE`, atomically stages its directory, and deletes the row/share links. Recursive deletion follows commit; the next sweep recovers staged directories after a crash or failed removal. A failed staging rename leaves the row for a later sweep. |
| `__init__.py` | Package init |

## For AI Agents

### Adding a New Utility
1. Create the module here
2. Implement functions with docstrings and explicit type hints (ruff enforces a broad rule set; see `[tool.ruff.lint]` in `pyproject.toml`)
3. Import it where needed
4. Add a test in `tests/` — note the naming: tests are named after the subject (`test_duration.py`, `test_public_url.py`, `test_host_stats.py`), **not** `test_utils_*.py`
5. Document it here if it is widely used

### Working with External Services
- **yt-dlp / FFmpeg:** subprocesses. Ruff's `S603`/`S607` are deliberately ignored because binaries are resolved from `PATH` with no shell; keep it that way.
- **Lalal.ai:** credentials come from the `settings` table; the HTTP calls live in the `gillbates-lalal-ai` package
- **GitHub API:** `updates.py` for the release check
- **GeoIP:** `auto_update_geoip_databases()` closes the cached `GeoIPDatabases` readers in `finally` when the updater exits, including cancellation. Preserve that lifecycle cleanup; `tests/test_client_ip_geoip.py` owns the regression.

### Database Path Safety
`db.py::_prepare_database_path()` uses `gillbates_sqlite_toolkit.prepare_private_path(repair=True)` for the database and existing `-wal`/`-shm` sidecars. Sidecars use `create=False`, with only missing files ignored. Keep validated owner-only repair instead of pathname `chmod` on database files: symlinks must be rejected without changing their targets. `tests/test_db_schema.py` owns symlink rejection and permission-repair coverage.

### Common Patterns
- **Error handling:** raise or return `None` explicitly; no silent fallbacks (ruff's `TRY`/`SIM` rules are on)
- **Paths:** use `pathlib` — `PTH` rules are enabled
- **Timestamps:** timezone-aware UTC; `DTZ` rules reject naive datetimes
- **Subprocesses:** always handle failure and a missing binary
- **Async:** most modules are synchronous; `host_stats.py`, `updates.py`, and `media_info.py` are async or provide async wrappers. Call modules via `asyncio.to_thread()` from async code if they do blocking I/O
- **Configuration:** read from the `settings` table or the documented environment variables

### Public URLs
`public_url.py` builds share URLs from the incoming request combined with the `public_hostname` **database setting**. An empty setting means "use the host of the request that created the link". There is no `FETCHLY_PUBLIC_URL` environment variable.

### Static Assets and Caching
`asset_url('/static/style.css')` renders `/static/style.css?v=<content hash>` — templates never carry a hand-written `?v=` token, and neither do the `import "./config.js"` specifiers inside the ES modules. Two lint rules keep it that way: `tools/eslint.config.mjs` (`no-restricted-syntax`) for the modules and the `templateAssetVersionHandwritten` source contract for the templates.

`VersionedStaticFiles` serves a URL whose `?v=` still matches the file as immutable for a year and everything else as `no-cache`, so a page held in a browser cache can never pin an outdated asset. The font preloads in `base.html` stay unversioned on purpose: they have to match the URL `@font-face` in `style.css` asks for.

### Host Stats
`host_stats.py` reads `/proc` and the filesystem directly. **psutil is not a dependency** — a comment in the module references psutil only to explain the field handling it mirrors. Do not add the import.

### Working with Watermarks
- **Validation:** `watermark_logo.py` checks type, dimensions and size (the client-side counterpart is `static/js/watermark-logo.js`, capped at 2 MiB)
- **Rendering:** `watermark.py` drives FFmpeg
- **Configuration:** the `video_watermark` setting toggles it
- **Upload path:** `POST /api/settings/watermark-logo`

### Working with Cookies
- **Import:** `cookie_import.py` normalizes header, request, JSON and Netscape input into a Netscape jar (called from `routes/cookies.py`)
- **Storage:** `cookies.py` resolves per-platform paths under `DATA_DIR`
- **Status:** `cookie_status.py` exposes usability to the UI (`routes/cookies.py`) and the worker (`worker.cookies_configured_for`)
- **Platform quirks:** documented in `platform.py`

## Dependencies

### Internal
- Imported by `/app/main.py`, `/app/routes/`, `/app/workers/`, `/app/auth/`, `/app/audio/`, `/app/integrations/`

### External
- **FFmpeg:** watermark rendering (subprocess)
- **yt-dlp:** platform handling (subprocess)
- **httpx2:** update check and outbound HTTP
- **markdown, nh3:** changelog rendering and sanitizing
- **Jinja2:** filter registration
- **Standard library:** `pathlib`, `hmac`, `secrets`, `subprocess`

No psutil. No argon2 — session tokens are HMAC-SHA256, signed in `app/auth/session.py`.

## Manual

### Testing Utilities
```bash
pytest tests/test_duration.py -v
pytest tests/test_public_url.py -v
pytest tests/test_host_stats.py -v
pytest tests/test_version_source.py -v     # version is read from pyproject.toml
pytest tests/test_watermark.py tests/test_watermark_logo.py -v
pytest tests/test_cookie_import.py tests/test_cookie_files.py tests/test_cookie_status.py -v
```

Most tests are unittest-style classes; use the helpers in `tests/_support.py` for database/API setup. Follow an existing pytest-function owner's fixture pattern where needed, as in `tests/test_private_wheels.py`.

### Debugging Watermark Issues
1. `ffmpeg -version` — confirm the binary is on `PATH`
2. Confirm the stored logo exists under `$DATA_DIR`
3. `pytest tests/test_watermark.py -v -s`
4. Read the FFmpeg stderr captured by the subprocess call

### Debugging Cookie Issues
1. Stored jars start with `# Netscape HTTP Cookie File`; check `analyze_cookie_file()` for the reason a jar is not usable
2. `pytest tests/test_cookie_import.py tests/test_cookie_status.py -v`
3. Check the per-platform path resolution in `cookies.py` against `$DATA_DIR`

### Version and Update Flow
1. `version.py` reads the version from `pyproject.toml` — the single source of truth
2. `updates.py` queries GitHub releases and compares
3. `/api/updates` serves the result to the Settings → System tile
4. `tests/test_version_source.py` guards the arrangement, including that every direct dependency is pinned with `==`

---

**Last Updated:** 2026-12-25\
**Language:** Python 3.14  
**Key Dependencies:** yt-dlp, FFmpeg, httpx2, markdown/nh3\
**Design:** Helpers with module-owned state where needed: `db.py` owns persistence, `assets.py` caches file digests, `version.py` caches version/build lookups, and `geoip.py` owns cached database readers and their updater-exit cleanup; configuration comes from the settings table or the environment
