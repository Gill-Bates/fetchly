# Resources & Workers

fetchly runs downloads, transcodes, and audio analysis concurrently inside a single
process, with limits that are sized to the host automatically.

## Why a single process

`WORKERS` must stay at `1`. The job queue and the SSE subscriber registry live in
process memory with no cross-process coordination:

- A second Gunicorn worker would process the same job twice
- Clients would subscribe for events to a process that never sees their job

The container refuses to start with any other value. Parallelism comes from the download
workers inside the one process.

## CPU detection

fetchly detects the **effective** CPU allocation, so a container limited to `--cpus=1.5` is sized for 1.5 CPUs rather than
for the host's core count.

## Auto-sizing

With every variable left at its default:

| Limit | Formula | Bounds |
|---|---|---|
| Download workers | `ceil(cpus × 1.5)` | 1–4 |
| Queue depth | `workers × 2` | — |
| Concurrent BPM analyses | `min(2, ceil(cpus))` | ≥ 1 |
| Concurrent transcodes | `min(2, ceil(cpus))` | ≥ 1 |
| Parallel fragments | `ceil(cpus × 1.5)`, capped by `free MB ÷ 64` | 2–8 |

Downloads get the most parallelism; transcoding and BPM analysis are CPU- and
memory-hungry and are held to at most two at a time. You can raise the download workers
to 8 in Runtime limits.

### Worked example

| Effective CPUs | Workers | Queue | Analysis | Transcode |
|---:|---:|---:|---:|---:|
| 0.5 | 1 | 2 | 1 | 1 |
| 1 | 2 | 4 | 1 | 1 |
| 2 | 3 | 6 | 2 | 2 |
| 4 | 4 | 8 | 2 | 2 |
| 8 | 4 | 8 | 2 | 2 |

Parallel fragments are the one limit re-evaluated per download rather than at startup:
with **Parallel fragments per download** on `Automatic`, a host that is currently short
on free memory gets fewer fragments than the CPU quota alone would allow (2 on 128 MB
free, 4 on 256 MB, 8 from 512 MB up). A fixed value of `1`–`16` skips the probe.

## Runtime settings and operator overrides

**Settings → General → Runtime limits** controls the download worker count, the parallel
fragments per download (`Automatic` by default), the download and transcode timeouts, and
the maximum source download size. A worker count of `0` means automatic sizing and
applies after the next restart. The
BPM-analysis limits and the Lalal result limit live in the Lalal.ai tile under
**Settings → Integrations**.

The remaining resource-governor limits are operator-level overrides. `0` means "auto".

| Variable | Effect |
|---|---|
| `WORKER_QUEUE_MAXSIZE` | Queue depth before submissions are rejected |
| `ANALYSIS_SEMAPHORE_LIMIT` | Concurrent BPM analyses |
| `TRANSCODE_SEMAPHORE_LIMIT` | Concurrent ffmpeg transcodes |

`CPU_SEMAPHORE_LIMIT` and `IO_SEMAPHORE_LIMIT` are reserved and have no effect.

```yaml
environment:
  TRANSCODE_SEMAPHORE_LIMIT: 1   # a small VPS that must stay responsive
```

## Backpressure

| Variable | Default | Description |
|---|---|---|
| `ENABLE_BACKPRESSURE` | on | Bound the job queue. Off makes the queue unlimited |
| `MEMORY_THRESHOLD_MB` | `256` | Stop accepting jobs below this much available memory |

A submission that finds the queue full, or too little available memory, is rejected with
`503 Service Unavailable`. Turning backpressure off makes the queue unbounded, which
trades a clear error for a possible out-of-memory kill.

## Timeouts

Download and transcode timeouts are configured in **Settings → General → Runtime
limits**; the BPM-analysis timeout lives in **Settings → Integrations → Lalal.ai**.
Container lifecycle timeouts remain deployment settings:

| Variable | Default | Applies to |
|---|---|---|
| `TIMEOUT` | 60 s | Gunicorn worker (container) |
| `GRACEFUL_TIMEOUT` | 15 s | Shutdown before SIGKILL (container) |

A subprocess that exceeds its timeout is terminated and the job is marked `error` with a
message you can act on.

## Sizing guidance

=== "Small VPS (1 CPU, 1 GB)"

    ```yaml
    environment:
      TRANSCODE_SEMAPHORE_LIMIT: 1
      ANALYSIS_SEMAPHORE_LIMIT: 1
      MEMORY_THRESHOLD_MB: 192
    ```

    Set **Download workers** to `2` in Runtime limits. BPM analysis is the heaviest
    step; if memory is tight, keep the analysis semaphore at 1 or leave analysis to a
    bigger host.

=== "Home server (4 CPU, 8 GB)"

    Leave everything at auto. The defaults land on 4 workers, an 8-deep queue, and 2
    concurrent transcodes.

=== "Download-heavy, transcode-light"

    ```yaml
    environment:
      TRANSCODE_SEMAPHORE_LIMIT: 2
    ```

    Set **Download workers** to `8` in Runtime limits, and raise **Parallel fragments
    per download** if the sources are fragmented — those two shape download
    parallelism.

## Observing

**Settings → System** shows storage, CPU, memory, and uptime of the host. A metric that
cannot be read stays empty.

```bash
curl -s http://127.0.0.1:8000/api/system/host    # requires a session
docker stats fetchly
```

!!! tip "Reading a full queue"
    Repeated `503`s on submit mean the queue is saturated, not that something is
    broken. Either raise **Download workers** in Runtime limits (if the host has
    headroom) or accept that the host is at capacity — raising
    `WORKER_QUEUE_MAXSIZE` alone only hides the wait.
