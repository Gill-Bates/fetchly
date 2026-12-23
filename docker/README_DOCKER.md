![fetchly logo](https://raw.githubusercontent.com/Gill-Bates/fetchly/main/.github/img/fetchly_black.svg)

# fetchly in Docker

Self-hosted media downloader for YouTube, TikTok, Instagram and Facebook, built for `linux/amd64` and `linux/arm64`. Paste a link, pick a format and follow the job on a live dashboard. The image bundles `ffmpeg`, `yt-dlp` and `deno`; audio trimming, BPM analysis and Lalal.ai stem separation are built in.

> **Security:** Publish the port on `127.0.0.1` until the admin account exists. A port without a host address is reachable from the whole network.

## Get started

Follow the [Quick Start](https://gill-bates.github.io/fetchly/getting-started/quick-start/): it generates `FETCHLY_SECRET_KEY` (fetchly refuses to start without it), mounts `/app/data` and starts the container.

The web interface is then available at `http://127.0.0.1:8000`. Create the admin account under **Settings → Security**.

## Tags

| Tag | Use it for |
| --- | --- |
| `latest` | Following the newest fetchly release |
| `<version>`, for example `1.3.4` | The newest release only: older version tags are removed after each stable release |

## Links

- [Documentation: configuration, reverse proxies, security and troubleshooting](https://gill-bates.github.io/fetchly/)
- [Docker Compose file](https://github.com/Gill-Bates/fetchly/blob/main/docker/docker-compose.yml)
- [Releases](https://github.com/Gill-Bates/fetchly/releases)
- [Source repository](https://github.com/Gill-Bates/fetchly)

## License

fetchly is released under the [Mozilla Public License 2.0](https://github.com/Gill-Bates/fetchly/blob/main/LICENSE).

The image also contains proprietary `gillbates-*` libraries as compiled modules. They are licensed under the Gill-Bates Proprietary Non-Commercial Software License: personal, non-commercial use as part of this image is allowed, any commercial use needs prior written permission. Their license texts ship inside the image, in the `*.dist-info/licenses` directory of each package.

The speedtest uses the upstream [`librespeed-cli`](https://github.com/librespeed/speedtest-cli) binary (LGPL-3.0); its license ships in `/usr/share/doc/librespeed-cli/LICENSE`. Each run uses bandwidth and shows your public IP address to the test server; `SPEEDTEST_ENABLED=false` switches it off.

[![Buy Me A Beer](https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20beer&emoji=%F0%9F%8D%BA&slug=tnsteinerx&button_colour=FFDD00&font_colour=000000&font_family=Cookie&outline_colour=000000&coffee_colour=ffffff)](https://www.buymeacoffee.com/tnsteinerx)
