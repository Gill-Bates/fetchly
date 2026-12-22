---
hide:
  - navigation
---

# fetchly { .hero-title }

<div class="hero" markdown>

![fetchly](assets/img/fetchly_black.svg#only-light){ .hero__logo }
![fetchly](assets/img/fetchly_white.svg#only-dark){ .hero__logo }

<p class="hero__tagline">
Self-hosted media downloader for YouTube, TikTok, Instagram, Facebook, Vimeo, Dailymotion, Reddit, X, Twitch, SoundCloud, Mixcloud, Bandcamp &amp; Apple Podcasts
</p>

<p align="center">
  <a href="https://github.com/Gill-Bates/fetchly/releases"><img src="https://img.shields.io/github/v/release/Gill-Bates/fetchly?logo=github&logoColor=white" alt="GitHub Release"></a>
  <a href="https://hub.docker.com/r/giiibates/fetchly"><img src="https://img.shields.io/docker/pulls/giiibates/fetchly?logo=docker&logoColor=white" alt="Docker Pulls"></a>
  <a href="https://github.com/Gill-Bates/fetchly/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MPL%202.0-green.svg" alt="License"></a>
</p>

[Get started](getting-started/quick-start.md){ .md-button .md-button--primary }
[View on GitHub](https://github.com/Gill-Bates/fetchly){ .md-button }

</div>

---

## What is fetchly?

fetchly is a single-container web application that turns `yt-dlp` into something you
can hand to a browser. Paste a link, preview the media, pick a format, and watch the
job run on a live dashboard — no command-line flags, no one-shot invocations.

Beyond downloading, fetchly trims audio on an interactive waveform, detects tempo with
two independent beat trackers, and — with an optional Lalal.ai key — separates vocals
from instrumentals. Everything runs on your own hardware, against a SQLite database on
a volume you control.

## Key Features

<div class="grid cards" markdown>

-   :material-download:{ .lg .middle } **Download**

    ---

    Video or audio from the [supported platforms](#supported-platforms), with format and
    quality picked from menus instead of `yt-dlp` flags.

    [:octicons-arrow-right-24: Downloads](features/downloads.md)

-   :material-view-dashboard:{ .lg .middle } **Live Dashboard**

    ---

    Every job status change — `queued`, `downloading`, `transcoding`,
    `analysis`, `done`, `error`, `cancelled` — streams to the browser over
    Server-Sent Events. No polling, no page reloads.

    [:octicons-arrow-right-24: Job Dashboard](features/jobs.md)

-   :material-waveform:{ .lg .middle } **Trimming**

    ---

    Cut a segment out of a downloaded track visually with wavesurfer.js, then export
    the trimmed audio without re-downloading.

    [:octicons-arrow-right-24: Audio Trimming](features/trimming.md)

-   :material-metronome:{ .lg .middle } **BPM Analysis**

    ---

    Tempo and beat confidence from a `beat_this` / Essentia cascade, cached by audio
    hash and folded into the download filename.

    [:octicons-arrow-right-24: BPM Analysis](features/bpm.md)

-   :material-microphone-variant:{ .lg .middle } **Stem Separation**

    ---

    Connect a Lalal.ai activation key to split vocals and instrumentals from any
    finished audio job.

    [:octicons-arrow-right-24: Stem Separation](features/stems.md)

-   :material-share-variant:{ .lg .middle } **Share Links**

    ---

    Hand out an unguessable link to a finished download. Recipients need no account,
    and you can cap how often each link works.

    [:octicons-arrow-right-24: Share Links](features/sharing.md)

-   :material-cookie:{ .lg .middle } **Platform Cookies**

    ---

    Paste a *Copy as cURL* command from your browser to reach age- or login-gated
    content, per platform.

    [:octicons-arrow-right-24: Platform Cookies](features/cookies.md)

-   :material-shield-lock:{ .lg .middle } **Hardened**

    ---

    Optional authentication, CSRF double-submit tokens, invisible anti-bot checks,
    per-route rate limits, and a non-root container.

    [:octicons-arrow-right-24: Security Overview](security/overview.md)

</div>

## Quick Start

```bash
export FETCHLY_SECRET_KEY="$(openssl rand -base64 32)"

# The container runs as UID 1000 and needs a data directory it can write to
mkdir -p data && sudo chown 1000:1000 data

docker run --rm \
  -p 127.0.0.1:8000:8000 \
  -e FETCHLY_SECRET_KEY \
  -v "$PWD/data:/app/data" \
  giiibates/fetchly:latest
```

!!! success "First Access"
    Open `http://127.0.0.1:8000`. Authentication is **off** on a fresh install and
    there is no built-in account — create an admin username and password under
    **Settings → Security** to require a login.

!!! warning "Never expose an unauthenticated instance"
    With authentication off, anyone who can reach the port can queue downloads and
    read every finished file. The command above therefore publishes on `127.0.0.1`
    only — `-p 8000:8000` without a host address binds to every interface. Enable
    authentication before widening it.

[:material-rocket-launch: Full Installation Guide](getting-started/installation.md){ .md-button .md-button--primary }
[:material-book-open-page-variant: Quick Start](getting-started/quick-start.md){ .md-button }

## Screenshots

=== "Dashboard"
    ![Dashboard](assets/img/screen_2.jpeg)

=== "Login"
    ![Login](assets/img/screen_1.jpeg)

## Supported Platforms

| | Platform | Video | Audio |
| --- | --- | :---: | :---: |
| <img src="assets/img/social/youtube_black.svg" alt="" class="fy-platform-icon"> | **YouTube** | :material-check: | :material-check: |
| <img src="assets/img/social/tiktok_black.svg" alt="" class="fy-platform-icon"> | **TikTok** | :material-check: | :material-check: |
| <img src="assets/img/social/instagram_black.svg" alt="" class="fy-platform-icon"> | **Instagram** | :material-check: | :material-check: |
| <img src="assets/img/social/facebook_black.svg" alt="" class="fy-platform-icon"> | **Facebook** | :material-check: | :material-check: |
| <img src="assets/img/social/soundcloud_black.svg" alt="" class="fy-platform-icon"> | **SoundCloud** | — | :material-check: |
| <img src="assets/img/social/mixcloud_black.svg" alt="" class="fy-platform-icon"> | **Mixcloud** | — | :material-check: |
| <img src="assets/img/social/bandcamp_black.svg" alt="" class="fy-platform-icon"> | **Bandcamp** | — | :material-check: |
| <img src="assets/img/social/applepodcasts_black.svg" alt="" class="fy-platform-icon"> | **Apple Podcasts** | — | :material-check: |
| <img src="assets/img/social/vimeo_black.svg" alt="" class="fy-platform-icon"> | **Vimeo** | :material-check: | :material-check: |
| <img src="assets/img/social/dailymotion_black.svg" alt="" class="fy-platform-icon"> | **Dailymotion** | :material-check: | :material-check: |
| <img src="assets/img/social/reddit_black.svg" alt="" class="fy-platform-icon"> | **Reddit** | :material-check: | :material-check: |
| <img src="assets/img/social/twitter_black.svg" alt="" class="fy-platform-icon"> | **X** | :material-check: | :material-check: |
| <img src="assets/img/social/twitch_black.svg" alt="" class="fy-platform-icon"> | **Twitch** | :material-check: | :material-check: |

Public URLs work without account cookies. Age- or login-gated content may work after
importing a current signed-in session under **Settings → Integrations**; platforms can
still reject stale or revoked sessions.

## Why fetchly?

| | fetchly | Plain `yt-dlp` |
|---|---|---|
| Interface | Web UI with format menus | CLI flags |
| Job tracking | Live dashboard with SSE | One-shot command |
| Audio trimming | Interactive waveform | Manual `ffmpeg` |
| Tempo detection | Built-in, cached | Not available |
| Stem separation | Lalal.ai integration | Not available |
| Sharing | Token links with use limits | Copy files yourself |
| Deployment | One Docker image | Install and maintain yourself |

## Built With

- [yt-dlp](https://github.com/yt-dlp/yt-dlp) + [yt-dlp-ejs](https://github.com/yt-dlp/ejs) and [deno](https://deno.land) — media extraction and YouTube JS-challenge solving
- [ffmpeg](https://ffmpeg.org/) — transcoding, audio trimming, and waveform generation
- [beat_this](https://github.com/CPJKU/beat_this) and [Essentia](https://essentia.upf.edu/) — BPM and beat-confidence analysis
- [wavesurfer.js](https://wavesurfer.xyz/) — browser-based waveform display and trim UI
- [FastAPI](https://fastapi.tiangolo.com/), [Gunicorn](https://gunicorn.org/) and [Uvicorn](https://uvicorn.dev/) — application framework and ASGI server
- [Lalal.ai](https://www.lalal.ai/) — optional vocals/instrumental stem separation

## Security

Authentication, CSRF protection, anti-bot checks, rate limits, and hardening advice
are described in the [Security Overview](security/overview.md).

## Community & Support

<div class="grid" markdown>

[:fontawesome-brands-github: GitHub Repository](https://github.com/Gill-Bates/fetchly){ .md-button }
[:fontawesome-brands-docker: Docker Hub](https://hub.docker.com/r/giiibates/fetchly){ .md-button }
[:material-bug: Report Issues](https://github.com/Gill-Bates/fetchly/issues){ .md-button }
[:material-history: Changelog](changelog.md){ .md-button }

</div>

## License

fetchly is released under the [Mozilla Public License 2.0](license.md).

---

<p align="center">
  Made with ☕ by <a href="https://github.com/Gill-Bates">Gill-Bates</a>
</p>
