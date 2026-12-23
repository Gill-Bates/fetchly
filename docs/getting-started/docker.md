# Docker Setup

Everything specific to running fetchly as a container.

## File permissions

The container runs as the unprivileged user with UID 1000 and changes no file ownership.
Only `/app/data` is writable.

The mounted `/app/data` must be writable by UID 1000. Docker creates a missing
`./data` bind-mount directory as `root:root`, so on a first start the container exits
with the exact command to run on the host:

```bash
sudo chown -R 1000:1000 ./data
```

A named volume needs no such step: a new, empty volume inherits the image's UID 1000
ownership of `/app/data`.

## Volume

Mount one volume at `/app/data`; everything that survives a container recreation is in
it. See [Storage & Retention](../configuration/storage.md#layout) for its content.

!!! danger "The data volume is sensitive"
    It holds signed-in platform sessions, your Lalal.ai key, and the admin password
    hash. Restrict its permissions and encrypt your backups.

## Container environment

The image and its entrypoint apply these defaults; override them only when you have a
reason:

| Variable | Default | Notes |
|---|---|---|
| `DATA_DIR` | `/app/data` | Use an absolute path |
| `HOST` | `0.0.0.0` | Bind address inside the container |
| `PORT` | `8000` | Also probed by the health check |
| `WORKERS` | `1` | **Must remain 1** — see below |
| `TIMEOUT` | `60` | Gunicorn worker timeout |
| `GRACEFUL_TIMEOUT` | `15` | Shutdown budget before SIGKILL |
| `ACCESS_LOG_FORMAT` | `[%(t)s] %(h)s "%(r)s" %(s)s %(b)s` | Gunicorn access-log format |
| `TORCH_HOME` | `${DATA_DIR}/.cache/torch` | Keeps the model checkpoint on the volume |

`UVICORN_HOST`, `UVICORN_PORT`, and `UVICORN_WORKERS` are accepted as fallbacks for
`HOST`, `PORT`, and `WORKERS`.

The full list of application variables is in
[Environment Variables](../configuration/environment.md). Download workers, timeouts,
input size, and the BPM and Lalal.ai limits are **not** environment variables — they are
set in the UI, see [Application Settings](../configuration/settings.md).

!!! danger "WORKERS must stay at 1"
    A second process runs jobs twice and breaks live updates, so the container refuses
    other values. To run more downloads at once, see
    [Resources & Workers](../configuration/resources.md).

## Health check

The container checks itself every 30 seconds. `GET /health` needs no sign-in and returns
only `{"status":"ok"}`, so orchestrators can probe it.

## Hardening

```yaml
services:
  fetchly:
    image: giiibates/fetchly:latest
    restart: always
    stop_grace_period: 20s
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    ports:
      - "127.0.0.1:8000:8000"   # bind to loopback; publish via a reverse proxy
    environment:
      FETCHLY_SECRET_KEY: "${FETCHLY_SECRET_KEY:?required}"
      FETCHLY_BEHIND_HTTPS: "1"
      FORWARDED_ALLOW_IPS: "172.18.0.0/16"
      TZ: Etc/UTC
    logging:
      driver: json-file
      options:
        max-size: "50m"
        max-file: "5"
    volumes:
      - ./data:/app/data
```

!!! tip "Read-only root filesystem"
    `read_only: true` works if you also mount `tmpfs` at `/tmp`.

Keep `stop_grace_period` above `GRACEFUL_TIMEOUT`, so fetchly can close its database
before Docker kills the container.

## Logs

```bash
docker logs -f fetchly
```

Set `LOG_LEVEL` to `debug`, `info`, `warning`, or `error`. The startup banner prints
the application version and build.

## Timezone

fetchly works in UTC throughout: job records, API and event payloads, and log lines
(`2026-10-26T12:34:56Z`). The web UI converts every date, time, and number to the
browser's locale and time zone, so there is nothing to set on the server. Keep
`TZ: Etc/UTC`; another value changes neither the UI nor the logs.

## Backups

Everything is in the volume. Stop the container so the database is checkpointed, then
copy the directory:

```bash
docker compose stop
tar czf fetchly-backup-$(date +%F).tar.gz data/
docker compose start
```

Restore by putting the directory back and starting the container. Databases are not migrated
between releases: a `jobs.db` written by an older release is not upgraded, and the container stops at startup with an error that names the file. Remove `jobs.db` (with `-wal` and `-shm`) to start fresh; jobs and settings are lost.
