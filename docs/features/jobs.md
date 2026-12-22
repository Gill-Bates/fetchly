# Job Dashboard

The dashboard lists your downloads. Status and progress update on their own; you do not
need to reload the page.

Above the list, the **All**, **Done**, and **Error** buttons filter by status, and the
search field filters by title or URL. Tiles show how many videos and minutes were
processed, the download traffic, and the Lalal.ai stem minutes.

!!! warning "Keep `WORKERS` at `1`"
    Live updates and the job queue work only with a single server process. See
    [Resources & Workers](../configuration/resources.md).

## Job statuses

| Status | Meaning |
|---|---|
| `queued` | Waiting for a download worker |
| `processing` | Reading source information and selecting the format |
| `downloading` | The source is being fetched |
| `transcoding` | The file is being converted |
| `analysis` | BPM detection is running; you can already download the file |
| `analysis_done` | Finished, with BPM analysis |
| `done` | Finished, without analysis |
| `error` | Failed. The message is shown, and you can retry |
| `cancelled` | Cancelled. You can retry |

A finished video whose codec is less widely supported (VP9 or AV1, see
[Video Codecs & Output Format](video-codecs.md)) is marked **Limited playback** in the
list and in the details dialog. Safari, iOS, and most TVs may not open it.

## Job actions

Each job has one main button that matches its state. For finished jobs, the arrow next
to **Download** opens more options.

| Action | Available |
|---|---|
| **Download** | Once the file is ready |
| **Cancel** | While the job is queued or running |
| **Retry** | After an error or a cancellation |
| **Share Video** / **Share Audio** | Once the file is ready, see [Share Links](sharing.md) |
| **Trim** | Audio jobs, see [Audio Trimming](trimming.md) |
| **Instrumental** / **A Cappella** | Audio jobs with Lalal.ai connected, see [Stem Separation](stems.md) |
| **Details** | Any job |

You cannot delete a single job. Jobs are removed by
[retention](../configuration/storage.md) or all at once with
[Remove all Jobs](#bulk-cleanup).

## Details and job page

The details dialog shows title, format, quality, duration, file size, status, and the
source URL. Under **Technical details** you find codec, bitrate, BPM, the job ID, and
the **Requester**: the IP address the job was submitted from, with country, city, and
network where known. See [Security](../security/overview.md).

Each job also has its own page at `/job/<job-id>` with the status, progress, BPM and
confidence, the requester, and the **Download** button.

A duration shows as `M:SS`, or `H:MM:SS` from one hour. An en dash means it is unknown.

## Hiding jobs from the history

**Settings → General → Retention → Enable Job History** decides whether a *new* job is
listed. A job submitted while it is off still runs and counts in the statistics, but is
left out of the list. Changing the setting does not change existing jobs. See
[Application Settings](../configuration/settings.md#general).

On phones and tablets, the separate **Show Job History** switch on the dashboard only
collapses the list in your browser.

## Starting the download automatically

**Settings → General → Downloads → Start Download after Processing** is on by default.
The browser then downloads a newly submitted job as soon as its file is ready. When it
is off, you start the download from the list. The setting applies to new jobs only. See
[Application Settings](../configuration/settings.md#general).

## Phones and tablets

On phones, tablets, and narrow windows, the job list shows compact cards instead of a
table.

A **Current job** card above the list keeps the download you just started visible, even
while **Show Job History** is off. It holds one job and is cleared by a page reload.

## Statistics

**Settings → General → Retention → Reset Statistics** restarts the counters. Jobs and
files are kept.

## Bulk cleanup

**Settings → General → Retention → Remove all Jobs** cancels running jobs and deletes
every job with its files.

!!! danger "There is no undo"
    Removing all jobs deletes the downloaded media too. Share links to those jobs stop
    working immediately.

If some files cannot be deleted, you get an error. Those jobs and their share links are
kept, so you can try again.

For automatic cleanup by age, use
[Storage & Retention](../configuration/storage.md).

## After a restart

Jobs that were being processed, downloaded, or converted when fetchly stopped are marked
`cancelled` with the message *"Cancelled because the application restarted during
processing"*. Use **Retry** to run them again.
