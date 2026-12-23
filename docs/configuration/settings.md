# Application Settings

Runtime settings live in the SQLite database and are changed in the UI at
**Settings**. They persist across restarts and upgrades with the data volume.

The Settings page has five tabs: **General**, **Processing**, **Integrations**,
**Security**, and **System**.

## General

The **General** tab has the panels **Retention**, **Sharing**, **Downloads**, and
**Runtime limits**.

| Setting | Panel | Key | Range | Default |
|---|---|---|---|---|
| Max. Job retention (days) | Retention | `retention_days` | slider: unlimited, 7, 14, 30, 90, 180, 365 | unlimited (`0`) |
| Enable Job History | Retention | `enable_job_history` | on/off | on |
| Start Download after Processing | Downloads | `download_auto_start` | on/off | on |
| Public hostname | Sharing | `public_hostname` | hostname or IP | empty |
| Max. uses per share link | Sharing | `share_link_max_uses` | slider: unlimited, 1, 10, 100, 1k, 5k, 10k | unlimited (`0`) |

The **Retention** panel also holds two destructive buttons. **Reset Statistics** restarts
the counters and keeps the job history. **Remove all Jobs** deletes every job and its
files; there is no undo, and share links to those jobs stop working immediately.

**Retention** — days after which an expired job is removed completely: its files, its
entry in the job history and its share links. Its numbers leave the statistics with it.
`0` keeps everything until you remove it explicitly. See
[Storage & Retention](storage.md).

**Enable Job History** — whether new jobs are listed in the dashboard's job history.
Switched off, a new job still runs normally and still counts in the statistics; it is
just left out of the dashboard list. The value is snapshotted onto each job when it is
submitted, so the setting applies to **new jobs only**: turning it off does not hide
jobs already in the list, and turning it on does not bring back jobs submitted while it
was off. This is separate from the **Show Job History** toggle on the dashboard, which
only collapses the list in your browser.

**Start Download after Processing** — whether a finished download starts automatically
in the browser, without an extra click. On (the default), the browser download begins
as soon as the job becomes downloadable, and the job still enters the job history like
any other. Off restores the previous behavior: the job sits in the history and the user
downloads it manually. This only affects the browser-triggered download; the file still
has to finish downloading and processing on the server first. Applies to **new jobs
only**, the same as **Enable Job History**.

**Max. uses per share link** — stored on each link at creation. Changing it never
retroactively re-opens or closes links already handed out. See
[Share Links](../features/sharing.md).

**Public hostname** — a bare hostname or IP (no scheme, port, or path) that share links
are built from. HTTPS is assumed when set. Empty means "use the host of the request
that created the link". See [Reverse Proxy](reverse-proxy.md).

### Runtime limits

Except for the download-worker count, changes apply to new
work immediately.

| Setting | Key | Range | Default |
|---|---|---|---|
| Download workers | `download_worker_count` | `0`–`8` | `0` (automatic; restart required) |
| Parallel fragments per download | `download_concurrent_fragments` | `Automatic` or `1`–`16` | `Automatic` (`0`) |
| Download timeout | `download_timeout_minutes` | `1`–`240` min | `60` min |
| Transcode timeout | `transcode_timeout_minutes` | `1`–`480` min | `120` min |
| Maximum source download size | `download_max_filesize_gib` | `1`–`100` GiB | `4` GiB |

**Download workers** sets how many downloads run at once. Restart after changing it.

**Parallel fragments per download** applies to fragmented DASH/HLS sources only.
`Automatic` (`0`) sizes it per download from the host's CPU quota and free memory,
between 2 and 8 fragments, so a small or currently loaded host backs off on its own.
The settings page names the value Automatic resolves to at that moment. Higher values
use more CPU. See [Resources](resources.md).

**Maximum source download size** bounds the size of the file yt-dlp fetches from the
platform (YouTube, TikTok, …), not the size of any file fetchly produces afterwards —
transcoding, trimming, or the watermark pass happen after the download completes and
are not covered by this limit. A source larger than the configured value fails the
download instead of being fetched and then rejected.

## Processing

The **Processing** tab is split into panels: **Output format** and **Watermark**.

| Setting | Panel | Key | Range | Default |
|---|---|---|---|---|
| Video output format | Output format | `download_output_mode` | `source`, `universal`, `hevc`, `av1` | `universal` |
| Embed video metadata | Output format | `embed_video_metadata` | on/off | on |
| Show Watermark | Watermark | `video_watermark` | on/off | off |
| Custom logo | Watermark | *(file, not a setting)* | SVG or PNG upload | built-in logo |

**Embed video metadata** adds metadata to downloaded video files. It applies to new
downloads only.

**Video output format** — a four-position slider that decides what `max` quality
means. The target codec is preferred at format-selection time, so a source that
already matches is downloaded and remuxed with no encoder involved.

**Source** (left) — the source rendition is passed through untouched: the highest
resolution the source offers, in the container those streams belong in (`.mp4`,
`.webm` for VP9/Opus, `.mkv` for AV1), with nothing lost. No encoder runs at all unless
the watermark is on (see below). Those
files do not play on Safari, iOS or most TVs, so jobs that produce one are marked
**Limited playback** in the job list.

**H.264 (Recommended)** (default; stored as `universal`) — the finished file is
guaranteed H.264/AAC in MP4.
The promise is kept at format selection first (an H.264 source is preferred over a higher resolution), which costs no CPU and no quality — you only give up the resolutions that
exist solely as VP9/AV1. A source with no H.264 rendition at all is re-encoded
afterwards, and only as far as needed: a file whose video is already H.264 but whose
audio is Opus keeps its video and only gets an AAC audio track.

**H.265 (HEVC)** (`hevc`) produces HEVC/AAC in MP4. fetchly copies an existing HEVC
video stream and encodes only when needed. The player must support HEVC.

**AV1** (right) — the finished video is guaranteed AV1, for the smallest file at a
given quality. An AV1 rendition is preferred at format selection, so a source that
already is AV1 is never re-encoded. Encoding to AV1 is
considerably slower than H.264 — budget for it before switching. The audio track is
left exactly as downloaded (AV1 is a video codec), and the source container is kept,
since AV1 is valid in `.webm`, `.mkv` and `.mp4` alike.

The setting applies to **new downloads only**. Nothing already on disk is touched:
fetchly never converts a finished file retroactively, so a job downloaded under one
mode keeps that format for good. The mode is read when a download starts, which means a
job still sitting in the queue picks up the new value, and retrying a failed or
cancelled job re-downloads it under the current mode.

A fresh install starts on **H.264**. Databases from older releases are not migrated, so
settings stored under earlier names (`download_compatible_output`, `download_mp4_preset`)
are ignored.

The watermark burns an overlay into the picture, which costs a video encode in every
mode — but the encode targets the mode's own codec, so the watermark never changes the
format you chose. Under **Source** it re-encodes into the codec the download arrived in
(H.264, HEVC, AV1, VP9 or VP8) and keeps the container; the file is then no longer a
bit-exact copy of the source, but it is still the same format. A codec fetchly has no
encoder for falls back to H.264 in MP4.

See [Video Codecs & Output Format](../features/video-codecs.md) for the full
trade-off between resolution, file size, compatibility and CPU time, and
[Downloads](../features/downloads.md#video-output-format) for the mechanics.

**Show Watermark** — burns the fetchly logo into the bottom-right corner of
every downloaded video, with the public hostname on a second line once one is set.
Audio-only jobs are unaffected. On `720p`/`480p` downloads this costs nothing
measurable. A `max` download otherwise needs no encoding, so the watermark adds an
encoding pass that takes noticeably long for 4K. Audio is left unchanged unless the
output format needs it re-encoded. Turn the switch off to leave `max` downloads
untouched.

**Custom logo** — upload an SVG or a PNG with transparency to replace the fetchly logo
in the badge. The logo in use stays on screen as a small preview; the trash button next
to it restores the bundled artwork. A PNG is stored as you exported it; an SVG is
rasterized in your browser and only the flattened PNG is stored. Either way the server
re-checks format, size, aspect ratio, and transparency and reports which check failed.
The file is stored at `data/logo/watermark-logo.png`, and the badge keeps your image's
proportions. Full detail in
[Downloads → Your own logo](../features/downloads.md#your-own-logo).

**Parallel fragments per download** is a General setting; see
[Runtime limits](#runtime-limits).

## Security

| Setting | Key | Notes |
|---|---|---|
| Admin username | `admin_username` | Letters, hyphens and underscores only |
| Admin password | `admin_password_hash` | At least 8 characters; only a hash is stored |
| Enable authentication | `enable_authentication` | Cannot be enabled before credentials exist |
| Session lifetime | `session_max_days` | `1`–`7` days, default `7`; absolute, counted from login |

!!! warning "No credentials, no authentication"
    A fresh install has no account and authentication is off. Saving a username and
    password is what makes the toggle available. There is no environment variable and
    no bootstrap password.

Details in [Authentication](../security/authentication.md).

## Integrations

### Platforms

The **Platforms** panel has one switch per supported platform, all on by default. Links
from a disabled platform are rejected, including queued jobs and retries, with the
message `<Platform> is disabled. Enable it under Settings, Integrations.`

### Cookies

Public URLs download signed out. Age-restricted, private, and login-walled content
needs a signed-in browser session, imported per platform — one tile each for YouTube,
TikTok, Instagram, and Facebook.

| Action | What it does |
|---|---|
| **Paste cookies** | Opens a dialog that walks you through copying the cookie request header out of your browser's dev tools, then stores what you paste. It stays open if the paste is rejected, so the text is not lost. |
| **Remove** | Deletes the stored jar for that platform. Shown only while one exists. |

Every tile shows a status badge plus a line describing what is actually stored — cookie
count and domains, expiry, when the jar was last written, and any missing login cookie.
The badge states and the detail chips are documented under
[Platform Cookies → What a tile shows](../features/cookies.md#what-a-tile-shows).

!!! info "A missing or expired jar never fails a download"
    Cookies are validated when they arrive and re-checked on every status read and
    before every download. While a platform's jar is missing, expired, or unusable,
    its downloads simply run signed out — public URLs keep working, gated ones fail
    with a login-required message. Nothing here has an environment variable; jars live
    in `DATA_DIR/cookies/` at mode `0600`.

Full walkthrough, accepted formats, and security notes in
[Platform Cookies](../features/cookies.md).

### Lalal.ai

| Setting | Key | Notes |
|---|---|---|
| Activation key | `lalalaai_auth_key` | Stored as a secret; never returned by `GET /api/settings` |
| Account email | `lalalaai_email` | Filled from the validated account |
| Validation state | `lalalaai_auth_is_valid`, `lalalaai_auth_checked_at`, `lalalaai_auth_last_error` | Maintained automatically; cached 5 minutes |
| Limit long tracks | `lalalaai_duration_guard` | On by default — blocks tracks over 10 minutes |
| BPM analysis track limit | `audio_analysis_max_minutes` | `0`–`240` min, default `15`; `0` analyzes tracks of any length |
| BPM analysis timeout | `audio_analysis_timeout_minutes` | `1`–`60` min, default `5`; a run that exceeds it is terminated and the job still finalizes |
| Lalal result limit | `lalal_max_download_gib` | `1`–`100` GiB, default `4`; caps stem files fetched back from Lalal.ai |

The three limits sit in the **Analysis & stem limits** section of the Lalal.ai tile. The tile also has a
**Disconnect** button that removes the Lalal.ai connection.
See [Stem Separation](../features/stems.md).

## System

### Speedtest

| Setting | Key | Range | Default |
|---|---|---|---|
| Scheduled | `speedtest_enabled` | on/off | on |

**Scheduled** measures the bandwidth of the host at application start and once a day.
**Run now** starts a measurement even while the switch is off. The panel shows
live progress and the latest result. `SPEEDTEST_ENABLED=false` disables both; see
[Environment Variables](environment.md#speedtest).

### Information

Read-only panels.

| Panel | Shows |
|---|---|
| System information | Storage, CPU, memory, and uptime of the host; on phones also the job statistics |
| Components | Installed versions of yt-dlp, yt-dlp-ejs, deno, ffmpeg, and WaveSurfer.js, with update status |
| Fetchly updates | Running and latest fetchly version; the refresh button checks again |
| Changelog | The release notes of the installed version |

### Update checks

fetchly compares each installed component with its upstream release and shows **Up to
date**, **Update available** (links to the release), **Check unavailable**, or
**Checking…**. Results are cached for 24 hours.

**Check unavailable** means fetchly could not compare: the upstream source could not be
read (no network, GitHub limit of 60 requests per hour per IP, timeout) or the installed
version is unknown. The badge tooltip says which. A failed check is retried after 15
minutes, and one failing component does not affect the others.

## The settings API

```http
GET  /api/settings      # 60/minute
POST /api/settings      # 5/minute
```

- Only a fixed allow-list of keys is writable; unknown keys are silently ignored
- Every value is parsed and range-checked server-side, not just in the browser
- Internal keys (`admin_password_hash`, `session_version`, `statistics_reset_at`) are
  never writable through the API
- Secret keys (`lalalaai_auth_key`) are never returned by `GET`

See [API Reference](../api/overview.md).
