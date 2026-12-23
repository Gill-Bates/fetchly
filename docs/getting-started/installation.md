# Installation

fetchly ships as a single Docker image that bundles every runtime dependency:
`ffmpeg`, `yt-dlp`, `yt-dlp-ejs`, `deno`, `librespeed-cli`, Essentia, and the `beat_this` beat
tracker.
Docker is the supported and recommended way to run it.

## Docker (recommended)

### Image

| | |
|---|---|
| Registry | [`giiibates/fetchly`](https://hub.docker.com/r/giiibates/fetchly) |
| Platforms | `linux/amd64`, `linux/arm64` |
| Exposed port | `8000` |
| Data volume | `/app/data` |
| Health check | `GET /health` every 30 s |

### Compose file

A fuller Compose file with logging, timezone, and hardening options ships in the
repository at [`docker/docker-compose.yml`](https://github.com/Gill-Bates/fetchly/blob/main/docker/docker-compose.yml):

```yaml title="docker/docker-compose.yml"
services:
  fetchly:
    image: giiibates/fetchly:${FETCHLY_TAG:-latest}
    container_name: fetchly
    restart: always
    stop_grace_period: 20s
    ports:
      - "${FETCHLY_BIND:-127.0.0.1}:${FETCHLY_PORT:-8000}:8000"
    environment:
      LOG_LEVEL: ${LOG_LEVEL:-info}
      TZ: Etc/UTC
      TIMEOUT: ${TIMEOUT:-60}
      FETCHLY_SECRET_KEY: "${FETCHLY_SECRET_KEY:?required - generate with openssl rand -base64 32}"
      FORWARDED_ALLOW_IPS: ${FORWARDED_ALLOW_IPS:-127.0.0.1,::1}
    logging:
      driver: json-file
      options:
        max-size: "50m"
        max-file: "5"
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    volumes:
      - type: bind
        source: ./data
        target: /app/data
        read_only: false
        bind:
          create_host_path: true
```

Create an `.env` file next to it:

```bash title=".env"
FETCHLY_SECRET_KEY=<output of: openssl rand -base64 32>
LOG_LEVEL=info
```

The container runs as UID 1000 and does not change ownership itself, so create the data
directory for it before the first start:

```bash
mkdir -p data
sudo chown 1000:1000 data
docker compose up -d
```

!!! tip "stop_grace_period"
    Keep `stop_grace_period` above the container's graceful shutdown budget
    (`GRACEFUL_TIMEOUT`, 15 s by default). The shutdown path stops the worker threads
    and checkpoints the SQLite WAL; killing it early can leave the WAL uncheckpointed.

!!! warning "The port is published on loopback"
    `FETCHLY_BIND` defaults to `127.0.0.1`, because a published port without a host
    address is reachable from every interface and a fresh install has no admin
    account yet. Set `FETCHLY_BIND=0.0.0.0` once authentication is configured, or
    keep the loopback binding and publish through a
    [reverse proxy](../configuration/reverse-proxy.md).

### Building the image yourself

Building requires Docker with BuildKit.

The private `gillbates-*` packages come from `Gill-Bates/python-libraries`.
Export `RELEASE_TOKEN` with a GitHub token that can read that repository;
`tools/docker-build.sh` first builds them into wheels (BuildKit secret), then
installs those wheels in the image build.

```bash
tools/docker-build.sh -t fetchly
```

The script resolves the newest FFmpeg build and the current Essentia revision
and passes both to `docker build`; it needs `curl`, `git` and `python3`.

!!! warning "arm64 builds are slow"
    The image compiles Essentia from source on every architecture (see
    [Essentia Build](../development/essentia.md)). Expect a long first build; use
    the published image where you can.

## Standalone (without Docker)

Supported for development and for hosts where Docker is not an option.

### Requirements

| Requirement | Notes |
|---|---|
| Linux | The host-stats and process handling are Linux-first |
| Python 3.14 | The version the image is built against |
| `ffmpeg` | On `PATH` — transcoding, trimming, waveform peaks |
| `yt-dlp` | On `PATH` |
| `deno` | On `PATH` — solves YouTube JS challenges via `yt-dlp-ejs` |
| `librespeed-cli` | Optional, for the [speedtest](../configuration/environment.md#speedtest) |
| `git` access to `Gill-Bates/python-libraries` | The `gillbates-*` dependencies come from this private repository; without read access `pip install -e .` fails |

### Steps

```bash
git clone https://github.com/Gill-Bates/fetchly.git
cd fetchly

python3.14 -m venv .venv
source .venv/bin/activate

pip install --index-url https://download.pytorch.org/whl/cpu --no-deps \
    $(uvx uv@0.14.0 export --frozen --no-hashes --no-emit-project --no-annotate --no-header | grep -iE '^(torch|torchaudio)==' | sed 's/ ;.*//')
pip install -e .
pip install yt-dlp yt-dlp-ejs

export FETCHLY_SECRET_KEY="$(openssl rand -base64 32)"
python run.py
```

`run.py` binds `HOST:PORT` (`127.0.0.1:8000` by default) and writes its data to the
`data/` directory of the checkout unless `DATA_DIR` says otherwise.

!!! note "Optional dependencies degrade gracefully"
    Essentia and `beat_this` are only needed for [BPM analysis](../features/bpm.md).
    If they are missing, downloads still work and analysis is skipped.

## First-run downloads

fetchly downloads GeoLite2 databases from GitHub at startup and checks daily for updates.
The job page uses them to show the requester's country, city and network.

The first BPM analysis downloads the `beat_this` model checkpoint (~81 MB) from
`cloud.cp.jku.at`. The container pins `TORCH_HOME` to `${DATA_DIR}/.cache/torch`, so
the download survives container recreation as long as the volume does.

## Upgrading

=== "Docker Compose"

    ```bash
    docker compose pull
    docker compose up -d
    ```

=== "docker run"

    ```bash
    docker pull giiibates/fetchly:latest
    docker rm -f fetchly
    # re-run your original docker run command
    ```

Docker Hub keeps only the newest release: its version tag and `latest`. Older
version tags are deleted after each stable release, so do not pin one in
`FETCHLY_TAG` or a Compose file, and do not count on pulling it to roll back.

The database schema is created at startup; databases from older releases are not migrated, and startup stops with an error naming the database file to remove if its schema does not match. **Settings → System** shows the
running version alongside the latest published release and the versions of the bundled
tools.

!!! tip "Back up before upgrading"
    Everything that matters lives in the mounted data volume. Stop the container and
    copy the directory:

    ```bash
    docker compose stop
    tar czf fetchly-backup-$(date +%F).tar.gz data/
    docker compose start
    ```

## Uninstalling

```bash
docker compose down
rm -rf data/   # deletes every job, download, cookie jar, and setting
```
