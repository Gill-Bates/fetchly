<!-- Parent: ../AGENTS.md -->

# app/ — FastAPI Backend

**Purpose:** Core FastAPI application, routing, worker coordination, database access, and business logic for media download, analysis, and processing.

The app module is the heart of fetchly: it handles HTTP requests, runs an in-process job queue, coordinates audio analysis, stores state in SQLite, and orchestrates interactions between the web UI and yt-dlp/FFmpeg/Lalal.ai.

## Key Files

| File      | Purpose                                                                                                                                              |
| --------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| `main.py` | FastAPI app initialization, middleware stack, lifespan hooks, static/template mounting, router registration, auth-gated `/openapi.json`  |

## Subdirectories

| Directory             | Purpose                                                                                                                                             |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `routes/`             | HTTP endpoint handlers: `api.py`, `auth.py`, `media.py`, `trim.py`, `cookies.py`, `lalal.py`, `share.py`, `events.py` (SSE)                         |
| `workers/`            | `worker.py` (download/transcode job processor) and `analysis_worker.py` (audio analysis submission)                                                 |
| `audio/`              | BPM and audio analysis: `analysis.py`, `cache.py`, `hashing.py`, `bpm.py`, `beat_this.py`, `cluster.py`, `naming.py`, `normalization.py`, `tags.py` |
| `integrations/lalal/` | Lalal.ai: `policy.py` (duration, quota and size guards); the API client is the `gillbates-lalal-ai` package                                                                |
| `auth/`               | `session.py` (HMAC session tokens), `credentials.py` (admin account), `rate_limit.py` (trusted proxies, client IP, sliding-window limiter)               |
| `runtime/`            | `governor.py` (resource governor), `speedtest.py` (bandwidth measurement) and `gunicorn_logging.py` (`FetchlyGunicornLogger`)                                                               |
| `utils/`              | Utilities: version, changelog, host stats, watermark, cookies (`cookie_import.py`, `cookie_status.py`, `cookie_args.py`), platform quirks, GeoLite2 lookups (`geoip.py`), static-asset cache busting (`assets.py`), startup banner, template filters, housekeeping, public URL, SQLite access (`db.py`)                          |
| `static/`             | Web assets: ES modules, CSS, images, self-hosted fonts, vendored Bootstrap 5 and WaveSurfer.js                                                      |
| `templates/`          | Jinja2 templates: `base.html`, `index.html`, `login.html`, `settings.html`, `job.html`, `share_error.html`, `macros/`        |

## For AI Agents

### Working on Backend Features
- **Adding new API routes:** add the handler to the right file in `routes/`, export the router in `routes/__init__.py`, then call `app.include_router(...)` in `main.py` — `routes/__init__.py` only re-exports, it does not register anything
- **Job processing:** modify `workers/worker.py`; test status transitions, error handling, cancellation
- **Audio analysis:** `audio/` and `workers/analysis_worker.py`. Both detectors produce tempo: `audio/bpm.py` runs essentia's `RhythmExtractor2013` first, then beat-this, and fuses the two by confidence. The only results are `bpm` and `bpm_confidence` — there is no separate "audio features" stage. MP3 ID3 tags (cover, Fetchly comment, `TBPM`) come from `audio/tags.py`: written by `routes/media.py` when the MP3 is made, and `TBPM` is added in place later once the analysis result exists; the audio hash covers the stored source, not the MP3.
- **Database schema:** edit the `CREATE TABLE` statements in `db.py`'s `_create_tables()`. There are no migrations and no schema version: a database from an older release is not upgraded. `_verify_schema()`, called by `init_db()` before schema creation, checks existing tables against the `CREATE` statements (columns via `PRAGMA table_info`, extras tolerated); `init_db()` raises `DatabaseSchemaError` with removal instructions (also for a file that is not a SQLite database or is corrupt; locked/busy errors pass through); `lifespan` logs it as `FATAL` and aborts startup. There is no `migration_version` table and no `_migrate_*` convention.
- **Authentication:** `auth/session.py` for tokens, `auth/credentials.py` for the admin account, `auth/rate_limit.py` for login limits; contract tests in `tests/test_auth_flow.py` and `tests/test_auth_credentials.py`
- **External APIs:** Lalal.ai: client from `gillbates_lalal_ai`, guards in `integrations/lalal/policy.py`; platform definitions in `utils/platform_registry.py`, URL validation in `utils/platform.py` and `utils/youtube.py`
- **Package lifecycle:** retain application-owned cleanup around package APIs: validated SQLite path repair and GeoIP reader closure in `utils/AGENTS.md`, manual speedtest lease release in `runtime/AGENTS.md`. Do not replace these with package reimplementations or assume task cancellation releases a resource before its coroutine starts.

### Working on Frontend Integration
- **Rendering job states:** the valid status set lives in `db.py`; update templates and `static/js/` if you add one
- **Reload recovery:** `GET /` also passes `active_jobs` (`db.list_active_jobs()`, ignores `include_in_history`) as `activeJobsBootstrapData`; `static/js/current-job.js` restores them, and `job_to_dict()` adds the worker's live `progress`/`eta_seconds`. Covered by `tests/test_active_jobs_reload.py`.
- **SSE events:** `routes/events.py` streams `text/event-stream`; `static/js/events.js` consumes it via `EventSource`. This is not a WebSocket.
- **Settings persistence:** the `settings` table, read and written through `/api/settings`
- **Watermark logo:** uploaded via `POST /api/settings/watermark-logo`, served from `GET /api/settings/watermark-logo/image`, rendered by `utils/watermark_logo.py`

### Testing
- **Unit tests:** `tests/test_*.py` — pytest runs mostly unittest-style classes; tooling owners such as `test_private_wheels.py` use pytest functions and fixtures
- **Shared setup:** subclass `IsolatedDbTestCase` or `WebAppTestCase` from `tests/_support.py`. `tests/conftest.py` imports `_support` for its `FETCHLY_SECRET_KEY` side effect, disables real speedtests and adds the CI scripts' import path; it defines no fixtures.
- **API contract tests:** `tests/test_output_modes.py`
- **Worker hardening:** `tests/test_worker_hardening.py`
- **Database:** `tests/test_db_job_statuses.py`, `tests/test_db_schema.py` (schema validation and safe database/sidecar permission repair)
- **Run tests:** `pytest`, or `pytest tests/test_worker_hardening.py -v`; `--cov` for coverage

### Common Patterns
- **Job statuses:** `queued`, `downloading`, `processing`, `transcoding`, `analysis`, `done`, `analysis_done`, `error`, `cancelled`. A `frozenset[str]` in `db.py`, validated on write — not an enum. Terminal set: `done`, `analysis_done`, `error`, `cancelled`; `ACTIVE_JOB_STATUSES` is every other status.
- **Worker pick-up:** `workers/worker.py` consumes an in-process `queue.Queue` sized by `WORKER_QUEUE_MAXSIZE`; a full queue rejects submissions with `503`. It does not poll the database on a timer.
- **Analysis flow:** after download the job moves to `analysis`, the analysis worker runs, results are written, and the status becomes `analysis_done`
- **Error handling:** worker exceptions are caught and logged, and the job is set to `error` with a message; the user can retry
- **Rate limiting:** in-house sliding-window limiter, `dependencies=[Depends(rate_limit("N/minute"))]` on sensitive routes; client IP resolved through the trusted-proxy logic in `auth/rate_limit.py`
- **CSRF:** `CSRFMiddleware` from `/middleware`, applied to the `/login`, `/logout` and `/api` prefixes

## Dependencies

### Internal
- `../middleware/csrf.py` — CSRF token generation/validation
- `./auth/rate_limit.py` — trusted-proxy and client-IP handling
- Cross-module: `workers/worker.py` imports `db`, `runtime.governor`, `workers.analysis_worker` and several `utils` modules, but **not** `routes`. Most route modules import `db`; `cookies.py` and `events.py` do not.

### External
- **Web:** FastAPI, Starlette, Uvicorn, uvicorn-worker, Gunicorn
- **Media:** yt-dlp (installed unpinned, outside `pyproject.toml`), yt-dlp-ejs, FFmpeg (subprocess)
- **Audio:** essentia (features; compiled from source in the image), beat-this (BPM, pulls torch), soundfile (beat-this's audio decoder since TorchAudio 2.9 moved decoding to the optional TorchCodec backend), numpy
- **Database:** SQLite via the stdlib `sqlite3` module
- **Security:** nh3 (HTML sanitizing), stdlib `hmac`/`secrets` for tokens
- **HTTP:** httpx2 (outbound calls to Lalal.ai and GitHub)
- **Templating:** Jinja2, markupsafe, markdown
- **Private packages:** gillbates-shutdown-handler (chains the SSE shutdown onto the server's signal handlers in `main.py`), gillbates-logging (banner rendering), gillbates-speedtest (librespeed-cli run and run guard, `runtime/speedtest.py`), gillbates-geoip (GeoLite2 download and lookups, `utils/geoip.py`), gillbates-github-release-checker (version lookup, ordering and stable-tag selection in `utils/version.py` and `utils/updates.py`), gillbates-lalal-ai (Lalal.ai API client, used in `routes/lalal.py`), gillbates-country-flags (bundled flag SVGs), gillbates-auth-toolkit (login honeypot in `routes/auth.py`), gillbates-sqlite-toolkit (connections and WAL checkpoint in `utils/db.py`), gillbates-watchdog (restarts crashed background services in `main.py`)

## Manual

### Database Schema
Defined in `db.py`'s `_create_tables()`; `init_db()` calls `_verify_schema()` before creating missing tables and indexes. Four tables:

- **jobs** — the job records the worker and UI operate on; status is constrained to the valid set
- **audio_analysis_cache** — analysis results keyed by audio content hash
- **share_links** — token, target job, creation time, usage limit and counter; availability follows the usage limit and the target job/artifacts, not a separate timed expiry
- **settings** — key/value store holding all runtime configuration, including the single `admin_username`

There is no `users` table and no `sessions` table. fetchly is single-admin: the account lives in `settings`, and sessions are stateless HMAC-signed tokens rather than database rows.

To add a field: extend the `CREATE TABLE` statement and the affected queries; existing databases are not altered.

### Worker Troubleshooting
If jobs stay in `queued`:
1. Confirm `WORKERS` is `1`. A second Gunicorn worker gets its own queue and its own governor, and neither can see the other's jobs.
2. Check the governor: `runtime/governor.py` sheds load when memory headroom drops below `MEMORY_THRESHOLD_MB` or the semaphores are saturated
3. Inspect the database: `sqlite3 "$DATA_DIR/jobs.db" "SELECT id, status FROM jobs WHERE status='queued' LIMIT 5"`
4. Check the logs on stdout/stderr — there is no log directory

### Adding a New Platform
1. Add the entry to `utils/platform_registry.py` (hosts, extractors, thumbnail CDNs, optional cookies) and regenerate `static/js/platforms.js`
2. Add its path validator to `utils/platform.py`
3. Add link rewriting to `utils/ytdlp.py` if yt-dlp's platform extractors cannot handle a link form
4. Extend `tests/test_media_url_contract.py`
5. Update `README.md` and the docs under `docs/features/`

### Logging
- **Application:** stdout/stderr. In the container, Gunicorn uses `FetchlyGunicornLogger` from `runtime/gunicorn_logging.py`.
- **Jobs:** failures are stored on the job record so the UI can show them
- There is no `/logs/` directory and no `analysis.log`

---

**Last Updated:** 2026-12-25\
**Python Version:** 3.14  
**Persistence:** stdlib `sqlite3`, synchronous, WAL  
**Key Dependencies:** FastAPI, yt-dlp, essentia, beat-this
