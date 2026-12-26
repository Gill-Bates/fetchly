# Environment Variables

Bootstrap, networking, storage, and process-level integration are configured with
environment variables. Compose reads a neighboring `.env` file for interpolation;
it passes only values declared under the service's `environment:` or `env_file:`
to the container. The supplied Compose file forwards a selected set of variables.

For another application variable, add an explicit entry to the service:

```yaml
environment:
  SPEEDTEST_ENABLED: "${SPEEDTEST_ENABLED:-true}"
  FETCHLY_BEHIND_HTTPS: "${FETCHLY_BEHIND_HTTPS:-0}"
```

Merge these entries into the existing `environment:` mapping, then recreate the
service with `docker compose up -d`. Alternatively, use a dedicated `env_file:`
containing only the variables intended for the application.

Everything that a *user* changes at runtime — credentials, retention, share limits, the
runtime limits, the Lalal.ai key — lives in the database instead; see
[Application Settings](settings.md).

!!! info "This page is the complete list"
    Every variable the application, the container entrypoint, and `run.py` read is
    documented below. Anything not listed here has no effect. The README covers only
    the handful an operator normally touches.

## Required

| Variable | Description |
|---|---|
| `FETCHLY_SECRET_KEY` | **Required.** Signs session cookies and the invisible anti-bot token. Generate with `openssl rand -base64 32`. The app refuses to start without it. It must be at least 16 bytes long; a shorter key stops startup. |

!!! danger "Treat the key as a secret and keep it stable"
    Rotating it invalidates every session and every pending login form. Never commit it
    to a repository or bake it into an image.

## Networking

| Variable | Default | Description |
|---|---|---|
| `HOST` | `0.0.0.0` in the container, `127.0.0.1` for `python run.py` | Bind address |
| `PORT` | `8000` | Bind port; also probed by the container health check |
| `FETCHLY_BEHIND_HTTPS` | `0` | Set to `1` when serving over HTTPS so session cookies are marked `Secure` |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` | Comma-separated trusted proxy IPs or CIDRs |

!!! warning "`FORWARDED_ALLOW_IPS` and `*`"
    A wildcard is **rejected**. Client IP is what the rate limiter keys on; trusting
    `X-Forwarded-For` from anyone lets a caller spoof their way around every limit. Set
    it to your proxy's address or network. See [Reverse Proxy](reverse-proxy.md).

In the container, `UVICORN_HOST`, `UVICORN_PORT`, and `UVICORN_WORKERS` are accepted as
fallbacks for `HOST`, `PORT`, and `WORKERS`. Prefer the plain names; the aliases exist
for compatibility with images that set them.

## Storage

| Variable | Default | Description |
|---|---|---|
| `DATA_DIR` | `data/` locally, `/app/data` in Docker | Database, per-job media directories, cookie jars, caches, model cache. See [Storage](storage.md#layout). Use an absolute path in Docker. |
| `TORCH_HOME` | `${DATA_DIR}/.cache/torch` | Where the `beat_this` checkpoint is cached. Keep it on the volume so the ~81 MB download survives a container recreate. Like `DATA_DIR`, it must be an absolute path that UID 1000 can write to; the container refuses to start if it resolves to a system directory (`/`, `/etc`, `/usr`, …). |

## Runtime

| Variable | Default | Description |
|---|---|---|
| `TZ` | `Etc/UTC` | Keep at UTC. Logs are always UTC; the UI shows times in the browser's time zone |
| `LOG_LEVEL` | `info` | `debug`, `info`, `warning`, or `error`. Successful requests for `/static/`, `/events` and `/health` are logged only at `debug` |
| `WORKERS` | `1` | Gunicorn processes — **must remain `1`** |
| `TIMEOUT` | `60` | Gunicorn worker timeout (container) |
| `GRACEFUL_TIMEOUT` | `15` | Shutdown budget before SIGKILL (container) |
| `ACCESS_LOG_FORMAT` | `[%(t)s] %(h)s "%(r)s" %(s)s %(b)s` | Gunicorn access-log format (container) |
| `UVICORN_TIMEOUT_GRACEFUL_SHUTDOWN` | `10` | Graceful shutdown budget in seconds for `python run.py` |

!!! danger "`WORKERS` must stay at 1"
    A second process runs jobs twice and breaks live updates. To run more downloads at
    once, see [Resources & Workers](resources.md).

## Speedtest

fetchly measures the bandwidth of its host at application start and once a day with
[`librespeed-cli`](https://github.com/librespeed/speedtest-cli) against public LibreSpeed servers.
Each run uses bandwidth on your line, and the server sees your public IP address. A failed run is
retried after 15 minutes. Settings → System shows the latest result, which is kept across restarts,
with live progress and a "Run now" button. Its "Scheduled" switch turns off only the start and daily
runs. A scheduled test waits until no download worker is active and retries after 15 minutes
if downloads are still running. Jobs submitted during a test stay queued until it finishes.

| Variable | Default | Description |
|---|---|---|
| `SPEEDTEST_ENABLED` | `true` | Set to `false` to disable scheduled and manual measurements |

The container image ships the binary. Outside Docker, install it as `/usr/local/bin/librespeed-cli`
or `/usr/bin/librespeed-cli`.

## Jobs and workers

Download worker count, download and transcode timeouts, and the maximum source download
size are configured in **Settings → General → Runtime limits**. The worker-count change
applies after the next restart; the other limits apply to new work immediately.

| Variable | Default | Description |
|---|---|---|
| `WORKER_QUEUE_MAXSIZE` | auto | Queue depth before submissions are rejected with `503` |

## Audio analysis

The maximum track length and processing timeout for BPM analysis are configured in
**Settings → Integrations → Lalal.ai**. A track limit of `0` means unlimited.

## Lalal.ai

The activation key is entered under **Settings → Integrations**. The maximum result
size is configured in the same **Settings → Integrations → Lalal.ai** tile. See
[Stem Separation](../features/stems.md).

## Advanced: resource limits

Defaults adapt to the detected CPU quota and memory. Change them only with a measured
reason.

| Variable | Description |
|---|---|
| `ANALYSIS_SEMAPHORE_LIMIT` | Concurrent BPM analyses |
| `TRANSCODE_SEMAPHORE_LIMIT` | Concurrent ffmpeg transcodes |
| `CPU_SEMAPHORE_LIMIT` | Reserved; setting it has no effect |
| `IO_SEMAPHORE_LIMIT` | Reserved; setting it has no effect |
| `MEMORY_THRESHOLD_MB` | New jobs are rejected below this much available memory (default `256`) |
| `ENABLE_BACKPRESSURE` | Bounds the job queue (default on) |

See [Resources & Workers](resources.md).

## Development

Only `python run.py` reads these; the container ignores them.

| Variable | Default | Description |
|---|---|---|
| `UVICORN_RELOAD` | off | Auto-reload on code changes |
| `UVICORN_RELOAD_DIRS` | `app/`, `middleware/` | Comma-separated directories to watch |
| `UVICORN_RELOAD_EXCLUDES` | `${DATA_DIR}`, `.git/` | Comma-separated paths to keep off the watcher |

See [Development Setup](../development/setup.md).

The startup banner and the log lines of `python run.py` honour `NO_COLOR` (disables
colour), `FORCE_COLOR` (forces it on) and `TERM=dumb` (disables it); otherwise colour
needs a terminal. `CLICOLOR_FORCE` affects only the `run.py` log lines.

## Build-time

| Variable | Description |
|---|---|
| `WAVESURFER_VERSION` | Shown in **Settings → System**. The container sets it automatically; you do not need to. A plain checkout shows `unavailable`. |

## Compose-file variables

These are interpolated by Docker Compose itself and never reach the application. They
are only defined by the shipped [`docker-compose.yml`](https://github.com/Gill-Bates/fetchly/blob/main/docker/docker-compose.yml).

| Variable | Default | Description |
|---|---|---|
| `FETCHLY_TAG` | `latest` | Image tag to pull. Only `latest` and the newest release's version tag stay on Docker Hub, so a pinned version stops being pullable after the next release |
| `FETCHLY_BIND` | `127.0.0.1` | Host address the port is published on. The default keeps a fresh, account-less install off the network; set `0.0.0.0` only after authentication is configured. |
| `FETCHLY_PORT` | `8000` | Host port published to the container |

## Example

```bash title=".env"
# Required
FETCHLY_SECRET_KEY=your-generated-key-here

# Behind a TLS-terminating reverse proxy
FETCHLY_BEHIND_HTTPS=1
FORWARDED_ALLOW_IPS=172.18.0.0/16

# Runtime
LOG_LEVEL=info

# Runtime download, BPM-analysis, and Lalal limits are configured in the UI.
```

## Precedence

1. Environment variables — operator-level, read at startup
2. Database settings — user-level, changed at runtime in the UI

No setting can be written from both sides, so there is nothing to resolve between them.
`SPEEDTEST_ENABLED=false` only switches the speedtest off as a whole, whatever its
**Scheduled** switch says. In particular, **no environment variable can set or override the
admin credentials** or the runtime limits; those exist only in the database.

!!! note "Variables removed in 1.1.1"
    `WORKER_COUNT`, `WORKER_TIMEOUT_DL`, `WORKER_TIMEOUT_TC`, `WORKER_MAX_FILESIZE`,
    `FETCHLY_MAX_ANALYSIS_SECONDS`, `FETCHLY_AUDIO_ANALYSIS_TIMEOUT_SECONDS`, and
    `FETCHLY_LALAL_MAX_DOWNLOAD_BYTES` are no longer read. Their replacements are the
    runtime limits in [Application Settings](settings.md); leaving them in an `.env`
    file is harmless but has no effect.
