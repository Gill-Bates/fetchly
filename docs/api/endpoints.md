# Endpoints

Every route, grouped by family. All limits are per client IP. Static assets under
`/static/*` are not listed.

!!! info "Generated schema"
    FastAPI publishes the live schema at `/openapi.json`.
    Once authentication is on, it is gated like everything else.

## Health

### `GET /health`

Unauthenticated liveness probe. Used by the container health check.

```json
{"status": "ok"}
```

## Pages

| Route | Limit | Description |
|---|---|---|
| `GET /` | — | Dashboard |
| `GET /settings` | — | Settings page |
| `GET /login` | 20/min | Login page (sets the CSRF cookie, embeds the anti-bot token) |
| `GET /job/{job_id}` | 120/min | Job detail page: player, waveform, metadata |
| `GET /favicon.ico` | — | Favicon (public) |
| `GET /flags/{code}.svg` | — | Country flag image (public) |
| `GET /openapi.json` | — | Generated API schema |

## Authentication

| Route | Limit | Body |
|---|---|---|
| `POST /login` | 5/min | JSON: `username`, `password`, `form_proof`, `contact_reference` |
| `POST /logout` | 20/min | — |

See [API Authentication](authentication.md).

## Jobs

### `POST /api/submit`

Form-encoded, CSRF-protected. 10/minute. Like every other mutating route under
`/api/*`, it requires the `X-CSRF-Token` header (or a `csrf_token` field) — see
[API Authentication](authentication.md#csrf).

| Field | Values |
|---|---|
| `url` | A [supported platform](../features/downloads.md#supported-platforms) URL |
| `type` | `audio`, `video`; audio-only platforms accept `audio` only |
| `quality` | `max`, `medium`, `small`; audio-only platforms accept `max` only |
| `confirm_duplicate` | `true` to accept a duplicate |

Returns the created job. `400` for an invalid value, an unsupported URL, or a disabled
platform. `409` with `{"detail": "duplicate_job", "existing_job": {...}}`
when an active or completed job already matches; the check and the insert are one
atomic database step, so parallel submits of the same link create only one job (unless
`confirm_duplicate` is `true`). `503` when the queue is full or memory headroom is low;
that check runs before the metadata probe, so a rejected submit does no lookup work.

The metadata probe runs with an 8 s budget and fills `video_title` and
`duration_seconds` on the new row, so the job carries a title and a length before the
download starts. A probe that fails or times out leaves both `null` and the job is
still created.

### `GET /api/jobs`

60/minute. Query: `offset` (≥ 0, default 0), `limit` (1–100, default 50).

Returns an array of job objects:

```json
[
  {
    "id": "0f5c...", "url": "https://...", "platform": "youtube",
    "video_title": "...", "video_meta_hover": "...",
    "type": "audio", "quality": "max", "status": "analysis_done",
    "created_at": "2026-09-01 12:00:00", "finished_at": "2026-09-01 12:01:14",
    "message": null, "filesize_bytes": 5242880, "duration_seconds": 214,
    "codec": "mp3", "bitrate_kbps": 192,
    "bpm": 128, "bpm_confidence": 0.87,
    "audio_hash": "...", "filename": "Some Track.mp3"
  }
]
```

### `GET /api/jobs/{job_id}`

60/minute. One job, same shape. `404` if unknown. It adds a `requester` object with the
IP address of the submitter and, when known, country, city, and network (`asn`, `as_org`).
While a job is downloading or transcoding, both job routes and the list also report
`progress` and `eta_seconds`.

### `POST /api/jobs/{job_id}/cancel`

30/minute. Stops a queued or running job and returns it. `400` for a finished job,
`409` if the state changed meanwhile.

### `POST /api/jobs/{job_id}/retry`

10/minute. Allowed only from `error` and `cancelled` — retrying an in-flight or
successful job would race the worker or duplicate a finished download. The **existing
row is reset in place**, keeping its id and its position in the list, and every result
field from the failed attempt (message, filesize, codec, …) is cleared so no stale data
shows while the retry runs. `409` while the previous attempt is still shutting down.

### `POST /api/jobs/remove-all`

2/minute. Cancels running jobs and deletes every job, its files, and its share links. No
undo. If some files cannot be removed, those jobs are kept and the answer is `500`.

### `GET /api/info`

20/minute. Query: `url`. Resolves title, duration, and thumbnail before submitting.

## Events (SSE)

| Route | Limit | Stream |
|---|---|---|
| `GET /events` | 30/min | All job state changes |
| `GET /api/jobs/{job_id}/events` | 30/min | One job |
| `GET /api/speedtest/events` | 30/min | Speedtest state: the current one first, then every change |

`text/event-stream`, keep-alive every 5 s, 32-event queue per client, 200 concurrent
connections maximum. The limit is reserved before the stream starts, so parallel
connects cannot exceed it; further requests get `503`. A `resync_required` event means
events were dropped; re-read the job state.

## Media

| Route | Limit | Description |
|---|---|---|
| `GET /download/{job_id}` | 30/min | The finished file; the name carries the BPM tag when known |
| `GET /audio-source/{job_id}` | 60/min | Audio stream for the player and waveform |
| `GET /thumbnail/{job_id}` | 120/min | The job's thumbnail |
| `GET /api/thumbnail/resolve` | 30/min | Resolve a media URL to a cached thumbnail URL |
| `GET /api/thumbnail-cache/{cache_key}` | 120/min | Serve a cached thumbnail |
| `GET /api/thumbnail-proxy` | 30/min | Proxy a remote thumbnail |

Thumbnail routes validate the content type against the actual bytes, and only fetch
from allow-listed hosts. The `yt-dlp` fallback of `/api/thumbnail/resolve` runs at most
two processes at once; when both are busy the endpoint answers `503` with `Retry-After`.

## Trimming

| Route | Limit | Description |
|---|---|---|
| `POST /api/trim/{job_id}` | 10/min | Body: `start`, `end` (seconds, float) |
| `DELETE /api/trim/{job_id}` | 30/min | Remove the job's trim outputs |
| `GET /api/trim/{job_id}/{trim_id}/download` | 30/min | Download one trim |

Audio jobs only, downloadable status, 1 second to 10 minutes. `trim_id` is
`<start_ms>_<end_ms>`. See [Audio Trimming](../features/trimming.md).

## Lalal.ai

| Route | Limit | Description |
|---|---|---|
| `GET /api/lalal/status` | 30/min | Auth and validation state plus `remaining_minutes` (`null` when unknown); `force_refresh=true` re-checks |
| `POST /api/lalal/auth/activation-key` | 5/min | Store and validate an activation key |
| `POST /api/lalal/auth/logout` | 10/min | Clear key, email, and cached validation |
| `POST /api/lalal/{job_id}` | 5/min | Query: `stem` (`vocals`/`instrumental`), `trimmed`, `trim_id` |
| `GET /api/lalal/download/{job_id}` | 10/min | Query: `stem` |

Lalal.ai always performs a vocals/instrumental split; `stem` selects which result comes
back. See [Stem Separation](../features/stems.md).

## Cookies

| Route | Limit | Description |
|---|---|---|
| `GET /api/cookies` | 30/min | Validity snapshot for every platform |
| `POST /api/cookies/{platform}` | 10/min | `multipart/form-data` upload of a jar |
| `POST /api/cookies/{platform}/paste` | 10/min | JSON `{"text": "..."}` — cURL, fetch, header, or JSON export |
| `DELETE /api/cookies/{platform}` | 10/min | Remove that platform's jar |

`platform` is `youtube`, `tiktok`, `instagram`, or `facebook`. Max 256 KiB, UTF-8. See
[Platform Cookies](../features/cookies.md).

## Share links

| Route | Limit | Description |
|---|---|---|
| `POST /api/share/{job_id}` | 20/min | Create or reuse a link |
| `GET /share/{token}` | 20/min | **Public.** Redeem a link |

```json
{"ok": true, "url": "https://.../share/<22-character token>", "max_uses": 5}
```

Every redeem failure returns the same `404` page. See
[Share Links](../features/sharing.md).

## Settings

| Route | Limit | Description |
|---|---|---|
| `GET /api/settings` | 60/min | Current settings; secrets excluded |
| `POST /api/settings` | 5/min | Write an allow-listed subset |
| `GET /api/settings/watermark-logo` | 60/min | Whether a custom watermark logo is installed, and its size |
| `GET /api/settings/watermark-logo/image` | 60/min | The stored logo as PNG (404 when none) |
| `POST /api/settings/watermark-logo` | 10/min | Install a logo (multipart `file`, PNG, max 2 MB) |
| `DELETE /api/settings/watermark-logo` | 10/min | Remove it; the bundled artwork applies again |

Writable keys: `retention_days`, `enable_job_history`, `download_auto_start`, `speedtest_enabled`, `embed_video_metadata`, `enable_authentication`,
`admin_username`, `admin_password`, `download_concurrent_fragments`, `download_output_mode`,
`video_watermark`, `lalalaai_duration_guard`, `share_link_max_uses`,
`public_hostname`, `disabled_platforms`, plus the runtime limits — `session_max_days`,
`download_worker_count`, `download_timeout_minutes`,
`transcode_timeout_minutes`, `download_max_filesize_gib`,
`audio_analysis_max_minutes`, `audio_analysis_timeout_minutes`,
`lalal_max_download_gib`. Their ranges are listed under
[Application Settings](../configuration/settings.md).

- Unknown keys are silently ignored, not rejected with an error
- `disabled_platforms` is a list of platform ids; an unknown id returns `400`, and URLs of a listed
  platform are refused with `400`
- Values are parsed and range-checked server-side
- `download_concurrent_fragments` accepts `0` for automatic host-based sizing
- `download_output_mode` accepts `source`, `universal`, `hevc` or `av1`; anything else returns
  `400` rather than being ignored
- `admin_username` and `admin_password` must be sent as a **pair** — the salt is
  username-derived, so a rename re-hashes and needs the plaintext
- Enabling authentication without stored credentials returns `400`
- Internal keys (`admin_password_hash`, `session_version`, `statistics_reset_at`) are
  never writable
- The watermark logo endpoint takes a **PNG**, never an SVG: the Settings page accepts
  both, uploads a PNG unchanged and rasterizes a dropped SVG in the browser first. The
  server re-derives format, size, aspect ratio and transparency from the uploaded bytes
  and answers `400` with the reason when any of them fails — see
  [Downloads](../features/downloads.md#your-own-logo)

## Statistics and system

| Route | Limit | Description |
|---|---|---|
| `GET /api/stats` | 30/min | Aggregate dashboard counters |
| `POST /api/stats/reset` | 5/min | Stamp a reset marker; job history is kept |
| `GET /api/stats/bpm-clusters` | 30/min | `limit` 1–2000; 5-BPM buckets, count-sorted |
| `GET /api/updates` | 30/min | Version check for fetchly and bundled components (24 h cache, 15 min after a failed lookup). `refresh=true` forces a new lookup, at most once per 15 min across all clients; otherwise `429` with `Retry-After`. `refresh_retry_after` (seconds) tells when a refresh is allowed again |
| `GET /api/system/host` | 60/min | Host storage, CPU, RAM, uptime |
| `POST /api/speedtest/run` | 5/min | Start a speedtest; answers `202`. `409` when one is running or `SPEEDTEST_ENABLED=false`, `429` when the last one is too recent |

## Error shape

Error shape and status codes are described in the
[API Overview](overview.md#status-codes).
