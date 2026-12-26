<!-- Parent: ../AGENTS.md -->

# tests/ — Test Suites

**Purpose:** Backend tests (pytest running mostly unittest-style classes, with pytest functions for tooling) and frontend tests (`node:test`), covering auth, cookies, BPM, watermarking, database behavior, API contracts, worker hardening, UI contracts and accessibility.

## Key Files

| File | Purpose |
| --- | --- |
| `conftest.py` | Imports `tests._support` for its side effect: `FETCHLY_SECRET_KEY` is set before pytest imports any test module. **Defines no fixtures.** |
| `_support.py` | Shared setup: the secret-key bootstrap plus `IsolatedDbTestCase` and `WebAppTestCase` base classes |
| `test_auth_credentials.py`, `test_auth_flow.py` | Admin credential handling, login/logout, session behavior, including that a cookie issued before an authentication off/on cycle stays invalid, and that login binds the session to the current auth version (`LoginVersionBindingTests`) |
| `test_csrf.py` | The double-submit CSRF token check and the additive Sec-Fetch-Site/Origin/Referer cross-site rejection |
| `test_cookie_files.py`, `test_cookie_import.py`, `test_cookie_routes.py`, `test_cookie_status.py` | Netscape parsing, header/cURL/JSON import (including request-target handling, `RequestTargetTests`), per-platform storage, routes, usability reporting |
| `test_bpm_beat_this.py`, `test_bpm_naming.py`, `test_bpm_normalization.py` | Tempo detection, the `_94bpm` tag folded into download filenames, octave/half-time normalization, and rejection of non-finite or sub-1 BPM values |
| `test_mp3_tags.py` | MP3 ID3 tags: cover (`attached_pic`, both edges <= 1280 px), Fetchly comment and `TBPM`; no thumbnail, no usable tempo, tagging failure never fails serving, filename and audio hash unchanged. Repeated cancellation waits for process reaping and offloaded file work before temp cleanup; unknown exit codes fail closed and probe paths cannot become options or protocols. Real-ffmpeg tests are `@pytest.mark.slow` |
| `test_watermark.py`, `test_watermark_logo.py` | FFmpeg compositing and uploaded-logo validation |
| `test_output_modes.py` | Format selection, post-download processing, and watermark interaction for `download_output_mode` |
| `test_db_job_statuses.py` | Job status transitions and the valid status set |
| `test_worker_hardening.py` | Worker resilience: failure handling, cancellation, recovery, the actionable message for login-gated sources (`AuthRequiredError`), the auth-error classifier (`AuthRequiredClassifierTests`) and the `cookies_configured` report |
| `test_active_jobs_reload.py` | A reloaded dashboard finds running jobs again (`list_active_jobs()`, including history-disabled jobs) with their last live progress |
| `test_updates.py` | Update check: per-component status (current/available/unknown) and `reason`, ffmpeg build comparison within the installed series, large release payloads, request headers, calendar/`v` version parsing, per-component isolation and timeout, short negative cache with failed-only retry |
| `test_runtime_settings.py` | Settings persistence |
| `test_speedtest.py` | Speedtest switches, stored results and endpoints; manual lease cleanup, explicit crash/cancellation state and scheduled retry after settings-read failure |
| `test_private_wheels.py` | Unchanged shared `tools/private_wheels.py` against `uv.lock`, equal Python bases, and Fetchly consumer smoke: exact optional exclusions, required-module failures and empty/optional-only trees; pytest functions with fixtures |
| `test_pyproject_deps.py` | The requirements export of `tools/pyproject-deps.py` |
| `test_db_schema.py` | A fresh database has the complete schema; re-running `init_db()` changes nothing; no schema version is stamped; an existing database with missing columns raises `DatabaseSchemaError` without being modified, extra columns/tables are tolerated; database/sidecar symlinks rejected without changing targets and existing file permissions repaired to owner-only |
| `test_job_paths.py` | The central per-job path helper: `jobs_dir()` is `DATA_DIR/jobs`, `job_dir()` resolves to `DATA_DIR/jobs/<uuid>` with the id UUID-validated and canonicalized, traversal and non-UUID names rejected, and both track the `DATA_DIR` env var |
| `test_host_stats.py` | Host metrics parsing |
| `test_changelog.py`, `test_version_source.py` | Changelog rendering; version source, exact direct-dependency pins, WaveSurfer version detection and generated `BUILD_INFO`; startup banner release notice and failed-lookup behavior |
| `test_duration.py`, `test_job_duration.py` | Duration parsing and job duration reporting; trim-request bounds (`TrimRequestBoundsTests`) and the stats cache clock (`StatsCacheClockTests`) |
| `test_lalal_minutes.py`, `test_lalal_policy.py`, `test_lalal_route_safety.py` | Lalal.ai quota (a balance of 0 stays distinct from unknown), policy guards, route safety (credential validation, duration guard, cleanup after finalize) |
| `test_platform_urls.py` | Platform URL validation edge cases in `app/utils/platform.py`: Facebook Story links, YouTube Shorts |
| `test_media_url_contract.py` | The authoritative media-URL accept/reject corpus: every supported grammar, each rejection with its message, and copy/paste normalization (surrounding whitespace, HTML-escaped `&`, zero-width characters) |
| `test_public_url.py` | Share-link host normalization and base-URL construction |
| `test_remove_all_jobs.py` | Bulk job deletion |
| `test_housekeeping_retention.py` | The retention sweep: `purge_old_jobs` batching, staged directory recovery, database writes continuing during recursive deletion, and removal of expired rows and share links; cache cleanup does not follow symlinks |
| `test_csp_wavesurfer.py` | CSP compatibility with the vendored WaveSurfer bundle |
| `test_template_filters.py` | Custom Jinja2 filters |
| `test_mobile_settings_layout.py` | Settings page layout on a mobile viewport |
| `test_status_mapping_parity.py` | Backend status vocabulary and the contract served to the frontend |
| `test_gunicorn_logging.py` | Custom Gunicorn logger |
| `test_stat_tile_captions.py` | Short captions on the Settings → System stat tiles |
| `test_assets.py` | Content-hash cache busting for `/static` assets: the `?v=` token is derived from the file, the URL it decorates resolves, and the token changes when the file does |
| `test_share_links.py` | Share-token entropy (≥128 bits), per-job distinctness, and what the redeem regex accepts — including shorter legacy tokens |
| `test_rate_limit_client_ip.py` | Client-IP resolution behind trusted proxies: repeated forwarded headers, right-to-left trust boundaries, bracketed and IPv4-mapped IPv6; malformed trusted suffixes fall back to the socket peer |
| `test_rate_limiter.py` | The sliding-window limiter: no boundary burst, rejections not recorded, per-route budgets, LRU eviction under key flood, also of a key whose window is still active (no lockout of new clients), IPv6 /64 sharing, spoofed `X-Forwarded-For` cannot hit a victim's bucket, and the exact set of rate-limited routes |
| `test_audio_source_header.py` | `X-Audio-Quality` on `/audio-source/{job_id}` reports storage provenance, not codec quality |
| `test_analysis_worker.py` | Analysis submission: what a completed analysis writes back, and staying responsive while waiting on the child process |
| `test_governor_semaphores.py` | `SharedSemaphore`: one budget per workload across worker threads and the event loop, cancellation safety, and the `*_sync` accessors returning the same object |
| `test_worker_cancel_retry_race.py` | The worker's terminal writebacks are conditional, so a stale cancel cannot land on a row a retry already moved |
| `test_release_tag_order.py` | Version ordering: architecture fragments are not versions, prereleases sort below their release, numeric parts compare as numbers, and longer versions are not truncated into equality; `latest` compares stable releases only (a higher RC does not block it). `prune_replaced.py` retains replaced indexes and children, shared and current objects, and rejects invalid recorded digests without deleting anything. |
| `test_release_publish.py` | `.github/scripts/release_publish.py`: the push refuses a tag that no longer names the scanned image ID and records the one digest the push reports; the index is verified against the matrix platforms and digest files. Publication writes and verifies only the run-specific candidate. Promotion refuses a conflicting version digest, is idempotent for an equal digest, uses fresh release ordering and recorded alias state for `latest`, and verifies the rollback index and its children. |
| `test_trivy_report.py` | `.github/scripts/trivy_report.py`: a report counts only with proof of coverage (expected classes with packages, the scanned artifact); fixable CRITICAL/HIGH without an unexpired `.trivyignore` entry block, unfixed ones are counted only; a missing, malformed or foreign report is a scanner failure (exit 2), never a clean scan. |
| `test_private_package_checks.py` | The allowlist for the private `gillbates-*` packages (compiled, stripped modules and re-export stubs only) and the registry cache layer scan: sources, bytecode and checkouts are flagged, compiled modules and public files pass |
| `test_session_lifetime.py` | The absolute session lifetime (`session_max_days`): default and range clamping, expiry at the exact boundary, and that the cookie's `Max-Age` never outlives the server-side check; sliding-refresh races and ordering (`SessionRefreshRaceTests`, `SessionRefreshOrderingTests`) |
| `test_client_ip_geoip.py` | Client-IP-to-GeoIP resolution backing the job detail "requester" tile; updater cancellation closes database readers |
| `test_memory_backpressure.py` | Governor memory-threshold backpressure |
| `test_metadata_executor_isolation.py` | A metadata lookup that outlives its `asyncio.wait_for()` timeout keeps running on a dedicated executor instead of starving the shared default one |
| `test_sse_events.py` | SSE subscriber lifecycle: registration must not outlive an abandoned stream, the connection cap is reserved atomically and its slot is released on every termination path, and abandoned per-job requests leave no dictionary entry |
| `test_submit_duplicates.py` | `insert_job_unless_active_duplicate`: parallel identical inserts create one job, `confirm_duplicate` still allows a second, a queue-full rejection leaves no blocking row, headroom is checked before the metadata lookup |
| `test_fs_lock.py` | `exclusive_file_lock`: cancellation while waiting for the lock and no leaked file descriptors |
| `test_governor_cgroup_memory.py` | Governor memory headroom from cgroup counters, with `inactive_file` treated as reclaimable |
| `test_retry_queued_cancel.py` | A retry after a cancel of a still-queued job does not enqueue the job twice |
| `test_thumbnail_fallback_bound.py` | The yt-dlp thumbnail fallback never exceeds its concurrency budget, answers `503` when saturated, and keeps its slot until the subprocess ends |

Discover Python test owners with `tests/test_*.py`; do not maintain a static file count.

## Subdirectories

| Directory | Purpose |
| --- | --- |
| `js/` | `node:test` suites (`*.test.mjs`): UI contracts, accessibility, layout stability, device profiles, console severity, network findings, audit result summaries, element-id contracts, toast/modal/CSRF/redirect safety, media URL validation |
| `js/helpers/` | `fake-dom.mjs` — the shared fake DOM |

## For AI Agents

### Working on Backend Tests
Most backend tests are **unittest-style classes executed by pytest**. Tooling owners such as `test_private_wheels.py` use pytest functions with built-in fixtures (`tmp_path`, `monkeypatch`, `capsys`) and parametrization. Follow the existing owner; `conftest.py` defines no fixtures, so database and TestClient setup use the base classes below, not assumed `db_session` or `client` fixtures.

- **New test file:** `test_<subject>.py` in `tests/`
- **Needs an isolated database:** subclass `IsolatedDbTestCase` from `tests/_support.py`
- **Needs a FastAPI TestClient:** subclass `WebAppTestCase`
- **Needs only the secret key:** nothing extra — `conftest.py` has already set it before your module is imported
- **Import order matters:** `tests/_support.py` must be imported before any `app.*` import, because `app/auth/session.py` and `app/main.py` require `FETCHLY_SECRET_KEY` at import time. Running under pytest this is automatic via `conftest.py`.
- **Mocking external services:** `unittest.mock.patch` for yt-dlp, FFmpeg and Lalal.ai calls
- **Run:** `pytest`, or `pytest tests/test_auth_flow.py -v`

```python
from tests._support import WebAppTestCase


class SubmitTest(WebAppTestCase):
    def test_rejects_missing_url(self):
        response = self.client.post("/api/submit", json={})
        self.assertEqual(response.status_code, 422)
```

- **Per-file ruff relaxations:** `tests/*` may use `assert`, fixed credentials, fixed temp paths and `print()` — see `[tool.ruff.lint.per-file-ignores]`
- **Markers:** `@pytest.mark.slow` marks tests that shell out to real ffmpeg/essentia
- **Strict config:** `addopts = "-q --strict-markers --strict-config"`, so an unregistered marker is an error
- **Warnings are errors:** `DeprecationWarning` raised from `app.*` or `middleware.*` fails the run

### Working on JavaScript Tests
- **New test file:** `feature-name.test.mjs` in `tests/js/`
- **Framework:** `node:test` with `node:assert/strict` — not vitest, not jest, not @testing-library

```javascript
import assert from "node:assert/strict";
import test from "node:test";

import { installFakeDom } from "./helpers/fake-dom.mjs";

const { body } = installFakeDom({ withBootstrap: false });

test("renders the empty state", () => {
    assert.equal(body.querySelector("[data-empty]"), null);
});
```

- **Run:** `npm test` → `node --test "tests/js/*.test.mjs"`. The glob is baked into the script, so appended CLI arguments do not filter it. To run one file: `node --test tests/js/toast.test.mjs`. To filter by name: `node --test --test-name-pattern "toast" tests/js/*.test.mjs`.
- **Accessibility and layout** are checked by the `ui-lint-*.test.mjs` suites here, and separately by the Playwright audit in `tools/ui-lint/` (`npm run ui-lint`)

### Testing Strategy
- **Unit:** single function or module behavior
- **Integration:** workflows through `WebAppTestCase`
- **Contract:** response shapes, and backend/frontend status parity (`test_status_mapping_parity.py`, `config-contract.test.mjs`)
- **Regression:** add a test for every bug fix

### Common Patterns
- **Assertions:** `self.assertEqual(...)` in Python unittest classes, plain `assert`/`pytest.raises` in pytest functions, `assert.equal(...)` in JavaScript
- **Job statuses in assertions:** use real values — `done`, `analysis_done`, `error`, `cancelled`, `queued`, `downloading`, `processing`, `transcoding`, `analysis`. There is no `completed` or `failed`.
- **Temp files:** `tempfile` / `tmp_path`; `IsolatedDbTestCase` handles database isolation including the `db._database_path_prepared` memoization gotcha
- **Naming:** `test_<feature>_<scenario>`

## Dependencies

### Internal
- `/app/` and `/middleware/` — the code under test
- `tests/_support.py` — the only shared setup layer

### External
- **Python:** pytest, pytest-asyncio, pytest-cov (exact pins in `[project.optional-dependencies] dev`), `unittest.mock`
- **JavaScript:** `node:test` and `node:assert/strict` run the suites. Some suites import `tools/ui-lint` runners and device profiles, which import Playwright and other audit packages. Install both the root packages and the separate `tools/ui-lint` packages. The Node suite does not launch browsers; the runtime audit is separate.

## Manual

### Running Tests
After the Python setup in [Development Setup](../docs/development/setup.md), install both JavaScript package sets once:

```bash
npm ci
npm ci --prefix tools/ui-lint
```

```bash
pytest                         # all Python tests
npm test                       # all JavaScript tests
pytest && npm test             # both, before committing
```

### Running Specific Tests
```bash
pytest tests/test_auth_flow.py
pytest tests/test_bpm_naming.py -v
pytest -m "not slow"                       # skip real-subprocess tests
node --test tests/js/toast.test.mjs
```

### Coverage
```bash
pytest --cov --cov-report=html
# Config lives in [tool.coverage.*] in pyproject.toml; source = app, middleware.
```

There is no enforced coverage threshold — neither `fail_under` in `pyproject.toml` nor `--cov-fail-under` in CI.

### Debugging Failed Tests
```bash
pytest tests/test_worker_hardening.py -v -s
pytest tests/test_worker_hardening.py --pdb
```

### CI Integration
`.github/workflows/ci.yml` runs, as separate jobs: `ruff check --output-format=github .`, `ruff format --check --diff .` and `pytest -q`; `npm run lint:js` / `lint:css` / `lint:contracts` / `npm test`; `pip check` after the CI dependency install; `bash -n` on the Docker entrypoint and Essentia build script, an AST parse of `docker/essentia_check.py`, the no-pinned-Essentia check, `shellcheck` on the two scripts and `docker build --check`; `actionlint` over the workflows; and the single-manifest and release-shaped-version checks. `.github/workflows/ui-audit.yml` runs the Playwright audit. All must pass.

---

**Last Updated:** 2026-12-25\
**Python:** pytest runner, mostly unittest-style classes, pytest-function fixtures where needed\
**JavaScript:** `node:test` + `node:assert/strict`  
**Discovery:** `tests/test_*.py`, `tests/js/*.test.mjs`
