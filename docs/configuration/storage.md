# Storage & Retention

Everything fetchly keeps lives under one directory: `DATA_DIR` (`/app/data` in the
container). Mount it and back it up.

## Layout

| Entry in `DATA_DIR` | Content | Safe to delete? |
|---|---|---|
| `jobs.db`, `jobs.db-wal`, `jobs.db-shm` | Jobs, settings, share links | No |
| `jobs/<job-id>/` | One directory per job: media, thumbnail, trims, stems | Not by hand; use retention or **Remove all Jobs** |
| `cookies/` | Imported platform sessions | No |
| `logo/` | Your watermark logo | No |
| `thumb-cache/`, `watermark-cache/` | Cached images | Yes |
| `update_check.json`, `.speedtest.*` | Update and speedtest state | Yes |
| `geolite2/` | GeoIP databases for the requester tile | Yes; downloaded again, until then country and network are not shown |
| `.cache/torch/` | BPM model (~81 MB) | Yes, while no analysis runs; downloaded again |

!!! danger "This directory is a credentials store"
    `cookies/` holds live, signed-in sessions for your own platform accounts, and
    `jobs.db` holds the admin password hash and your Lalal.ai activation key. Restrict
    its permissions and encrypt your backups.

## Retention

**Settings → General → Retention** (`0`–`365` days, default `0`)

`0` means unlimited: jobs are kept until you remove them explicitly. Any other value is
the number of days a finished job survives — and it is the whole job that goes, not just
its files: the row leaves the database too, so the job disappears from the job history
and its numbers leave the statistics.

## Automatic cleanup

Every hour fetchly:

- removes expired jobs completely (history entry, files, share links) according to the
  retention setting; with unlimited retention nothing expires
- removes cached thumbnails and watermark badges older than **7 days**
- removes leftover job directories that belong to no job

## Manual cleanup

| Action          | Where             | Effect                                 |
| --------------- | ----------------- | -------------------------------------- |
| Remove all Jobs | Settings → General → Retention | Removes every row and every directory  |
| Delete a trim   | Job page          | Removes trim outputs, keeps the source |

There is no per-job delete action in the UI or API — only the bulk
**Remove all Jobs** action and the automatic retention sweep remove job rows and their
directories.

!!! warning "Removing jobs breaks their share links"
    Links to a removed job return the standard "link unavailable" page immediately.

## Disk usage

**Settings → System → Host resources** shows storage alongside CPU, RAM, and uptime.

```bash
du -sh data/
du -sh data/*/ | sort -rh | head
```

Video jobs at `max` quality dominate. If space is tight:

- Set a retention period instead of leaving it unlimited
- Prefer `720p` or audio-only where the source resolution does not matter
- Cap the input in **Settings → General → Runtime limits**

## Upgrades

A database written by an older release is not migrated. If it does not fit the new
release, fetchly stops at startup and names the database file. Back it up if needed,
remove `jobs.db` (with `jobs.db-wal` and `jobs.db-shm`), and restart. Jobs and settings
are lost.

## Backup and restore

=== "Backup"

    ```bash
    docker compose stop
    tar czf fetchly-backup-$(date +%F).tar.gz data/
    docker compose start
    ```

=== "Restore"

    ```bash
    docker compose down
    rm -rf data/
    tar xzf fetchly-backup-2026-09-01.tar.gz
    docker compose up -d
    ```

Stop the container first; a copy taken while it runs can be inconsistent.

!!! tip "A smaller backup"
    To back up only the configuration and job history, take `jobs.db*` and `cookies/`
    and skip the job directories. You lose the downloaded media but keep every setting,
    credential, and record.

## Moving to another host

Copy the data directory, point the new instance's `DATA_DIR` at it, and set the **same
`FETCHLY_SECRET_KEY`**; the stored admin password depends on it.
