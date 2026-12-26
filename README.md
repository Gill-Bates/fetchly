<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/img/fetchly_white.svg">
    <img src=".github/img/fetchly_black.svg" alt="fetchly" width="400">
  </picture>
</p>

<p align="center">
  <b>Self-hosted media downloader for YouTube, TikTok, Instagram, Facebook, Vimeo, Dailymotion, Reddit, X, Twitch, SoundCloud, Mixcloud, Bandcamp &amp; Apple Podcasts.</b><br>
  Paste a link, preview it, pick a format — with a live job dashboard, waveform audio trimming, BPM analysis, and Lalal.ai stem separation.
</p>

<p align="center">
  <a href="https://github.com/Gill-Bates/fetchly/releases"><img src="https://img.shields.io/github/v/release/Gill-Bates/fetchly?logo=github&logoColor=white" alt="GitHub Release"></a>
  <a href="https://hub.docker.com/r/giiibates/fetchly"><img src="https://img.shields.io/docker/pulls/giiibates/fetchly?logo=docker&logoColor=white" alt="Docker Pulls"></a>
  <a href="https://hub.docker.com/r/giiibates/fetchly"><img src="https://img.shields.io/docker/image-size/giiibates/fetchly?logo=docker&logoColor=white" alt="Docker Image Size"></a>
  <br>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MPL%202.0-green.svg" alt="License"></a>
  <img src="https://img.shields.io/badge/Platform-linux%2Famd64%20|%20linux%2Farm64-lightgrey?logo=linux&logoColor=white" alt="Platform">
</p>

<p align="center">
  <a href="#quickstart"><img src="https://img.shields.io/badge/Quick%20Start-168B75?style=for-the-badge&logo=docker&logoColor=white" alt="Quick Start"></a>
  <a href="https://gill-bates.github.io/fetchly/"><img src="https://img.shields.io/badge/Documentation-34495E?style=for-the-badge&logo=readthedocs&logoColor=white" alt="Documentation"></a>
</p>

---

<p align="center">
  <img src=".github/img/screen_2.jpeg" alt="fetchly dashboard: link input, video preview, format picker, and recent downloads" width="800"><br>
  <em>Dashboard — paste a link, preview the media, pick a format, and track every job live.</em>
</p>

<details>
  <summary align="center"><b>More screenshots</b></summary>
  <br>
  <p align="center">
    <img src=".github/img/screen_1.jpeg" alt="fetchly login screen" width="800"><br>
    <em>Authenticated login with invisible, server-verified anti-bot protection.</em>
  </p>
  <p align="center">
    <img src=".github/img/screen_3.jpeg" alt="fetchly settings: Lalal.ai integration and per-platform cookie tiles" width="800"><br>
    <em>Integrations — connect Lalal.ai for stem separation and paste browser cookies for sign-in-only downloads.</em>
  </p>
  <p align="center">
    <img src=".github/img/screen_4.jpeg" alt="fetchly settings: host resources, component versions, update check, and changelog" width="800"><br>
    <em>System — host resources, component versions, one-click update checks, and the in-app changelog.</em>
  </p>
</details>

<br>

## Supported platforms

| | Platform | Video | Audio |
| --- | --- | --- | --- |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/youtube_white.svg"><img src=".github/img/social/youtube_black.svg" alt="YouTube" width="24"></picture> | **YouTube** | ✅ | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/tiktok_white.svg"><img src=".github/img/social/tiktok_black.svg" alt="TikTok" width="24"></picture> | **TikTok** | ✅ | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/instagram_white.svg"><img src=".github/img/social/instagram_black.svg" alt="Instagram" width="24"></picture> | **Instagram** | ✅ | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/facebook_white.svg"><img src=".github/img/social/facebook_black.svg" alt="Facebook" width="24"></picture> | **Facebook** | ✅ | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/soundcloud_white.svg"><img src=".github/img/social/soundcloud_black.svg" alt="SoundCloud" width="24"></picture> | **SoundCloud** | — | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/mixcloud_white.svg"><img src=".github/img/social/mixcloud_black.svg" alt="Mixcloud" width="24"></picture> | **Mixcloud** | — | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/bandcamp_white.svg"><img src=".github/img/social/bandcamp_black.svg" alt="Bandcamp" width="24"></picture> | **Bandcamp** | — | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/applepodcasts_white.svg"><img src=".github/img/social/applepodcasts_black.svg" alt="Apple Podcasts" width="24"></picture> | **Apple Podcasts** | — | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/vimeo_white.svg"><img src=".github/img/social/vimeo_black.svg" alt="Vimeo" width="24"></picture> | **Vimeo** | ✅ | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/dailymotion_white.svg"><img src=".github/img/social/dailymotion_black.svg" alt="Dailymotion" width="24"></picture> | **Dailymotion** | ✅ | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/reddit_white.svg"><img src=".github/img/social/reddit_black.svg" alt="Reddit" width="24"></picture> | **Reddit** | ✅ | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/twitter_white.svg"><img src=".github/img/social/twitter_black.svg" alt="X" width="24"></picture> | **X** | ✅ | ✅ |
| <picture><source media="(prefers-color-scheme: dark)" srcset=".github/img/social/twitch_white.svg"><img src=".github/img/social/twitch_black.svg" alt="Twitch" width="24"></picture> | **Twitch** | ✅ | ✅ |

<img src=".github/img/dlp-logo.svg" alt="yt-dlp" width="60"> fetchly is based on and depends on [yt-dlp](https://github.com/yt-dlp/yt-dlp). Therefore, it only supports the platforms that yt-dlp supports.

## Download, shape, share

fetchly turns `yt-dlp` into a self-hosted media workspace. Pick formats in a web UI,
follow every job live, trim audio visually, find its tempo, create stems, and share
finished downloads from your own server. Only the optional stem separation sends audio
to another service, Lalal.ai.

## Features

| Feature | What you get |
| --- | --- |
| **Download everywhere** | Video or audio from YouTube, TikTok, Instagram, Facebook, Vimeo, Dailymotion, Reddit, X, and Twitch. SoundCloud, Mixcloud, Bandcamp, and Apple Podcasts download as audio. |
| **Live dashboard** | Follow every job from queued through downloading and analysis to finished, cancelled, or failed. |
| **Quality choice** | Pick a quality, then Source, H.264, H.265, or AV1 for the highest tier. AV1 needs an AV1-capable device (iPhone 15 Pro and newer). |
| **Metadata** | Video metadata and chapters are embedded by default. |
| **Watermark** | Burn the fetchly logo or your own SVG/PNG, plus your hostname, into every video. Optional. |
| **Visual trimming** | Cut audio on an interactive waveform before you download. |
| **BPM detection** | Tempo and beat confidence guide trimming and land in the MP3's `TBPM` ID3 tag. |
| **Stem separation** | Split vocals and instrumentals with Lalal.ai. Tracks over 10 minutes are refused up front unless you switch the limit off. |
| **Share links** | Send a finished download to anyone, no account needed, with an optional use limit. |
| **Self-hosted and private** | Persistent storage, authentication, CSRF protection, anti-bot checks, and rate limiting. |
| **Login-only videos** | Warns right away when cookies are missing. Import them from a cURL, fetch, or PowerShell request, headers, or JSON. Cookies for other domains are rejected. |
| **Platform control** | Switch individual platforms off; their queued jobs and retries are blocked too. |
| **Speedtest** | Measures bandwidth at startup and once a day, which shows your public IP to the test server. Turn the schedule off in **Settings → System** or set `SPEEDTEST_ENABLED=false`. |
| **Small-host friendly** | Memory backpressure follows the container's cgroup limit, so queued jobs wait instead of exhausting RAM. |
| **One Docker image** | The complete application and all dependencies in a single image. |

## Quickstart

Docker is the recommended way to run fetchly. The image ([Docker Hub](https://hub.docker.com/r/giiibates/fetchly)) bundles `ffmpeg`, `yt-dlp`, `yt-dlp-ejs`, and `deno` — nothing else to install.

### Docker Compose

```yaml
# compose.yaml
services:
  fetchly:
    image: giiibates/fetchly:latest
    container_name: fetchly
    restart: unless-stopped
    stop_grace_period: 20s
    ports:
      # Loopback until the admin account exists — a port published without a
      # host address is reachable from the whole network.
      - "127.0.0.1:8000:8000"
    environment:
      FETCHLY_SECRET_KEY: "${FETCHLY_SECRET_KEY:?generate with: openssl rand -base64 32}"
    volumes:
      - ./data:/app/data
```

```bash
export FETCHLY_SECRET_KEY="$(openssl rand -base64 32)"
mkdir -p data && sudo chown 1000:1000 data  # the container runs as UID 1000
docker compose up -d
```

A fuller compose file with log rotation, a pinned timezone, trusted-proxy and port variables, and dropped container capabilities lives in [`docker/docker-compose.yml`](docker/docker-compose.yml).

Open <http://127.0.0.1:8000> and create an admin account in **Settings → Security**.
Only then widen the port binding (`0.0.0.0:8000:8000`) or put fetchly behind a
reverse proxy. `stop_grace_period` stays above the container's 15 s graceful
shutdown so the SQLite WAL checkpoint completes.

## Learn more

The [fetchly documentation](https://gill-bates.github.io/fetchly/) covers installation,
configuration, reverse proxies, security, platform cookies, the API, and troubleshooting.

## License

fetchly is released under the [Mozilla Public License 2.0](LICENSE). The Docker image also contains
proprietary `gillbates-*` libraries as compiled modules: personal, non-commercial use as part of the
image is allowed, any commercial use needs prior written permission from the copyright holder.

---

<p align="center">
  <a href="https://www.buymeacoffee.com/tnsteinerx">
    <img src="https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20beer&emoji=%F0%9F%8D%BA&slug=tnsteinerx&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff" alt="Buy Me A Coffee">
  </a>
</p>
