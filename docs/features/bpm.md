# BPM Analysis

fetchly detects the tempo of every audio job. You see the BPM in the job list, in the
details dialog, and on the job page with a confidence value. It also helps in the trim
dialog and is added to the download name.

## How it behaves

- Analysis runs after the download. While the job shows `analysis`, you can already
  download and trim the file. The BPM appears on its own when analysis finishes.
- Only the **first 120 seconds** of a track are analyzed.
- Results are reported in the range **70–180 BPM**. A half-time or double-time reading
  is doubled or halved into that range.
- Two detectors are used when both are installed. A result is more reliable when its
  confidence value is higher.
- The same audio is analyzed only once; downloading it again reuses the result.
- A track may end up with no tempo. Downloads work as usual then.

## Tempo in the file name and tags

A detected tempo is added to the name your browser saves, right after the title:

| On disk | Downloaded as |
|---|---|
| `Some Track.source.mp3` | `Some Track_94bpm.source.mp3` |
| `Some Track_vocals.mp3` | `Some Track_94bpm.source_vocals.mp3` |

Video jobs and jobs without a tempo keep their name.

## ID3 tag (TBPM)

The MP3 you download also carries the tempo as a whole number in the `TBPM` tag, which
players and DJ software read. If you downloaded the file before the analysis finished,
download it again to get the tag. Cover and comment are kept.

## Limits

| Setting | Default | Meaning |
|---|---|---|
| BPM analysis track limit (min) | 15 | Longer audio is skipped; `0` means no limit |
| BPM analysis timeout (min) | 5 | Longest time one analysis may take |

Both are under **Settings → Integrations → Lalal.ai → Analysis & stem limits**. That
section appears only while Lalal.ai is connected; the limits apply either way. See
[Application Settings](../configuration/settings.md). Operators can also limit how many
analyses run at once, see [Resources & Workers](../configuration/resources.md).

## Model download and offline hosts

The first analysis downloads a model file of about 81 MB from `cloud.cp.jku.at`. In the
container it is stored on the data volume, so this happens once.

!!! note "Offline hosts"
    Without access to that host, only one detector is used. Tempo detection still works,
    but is somewhat less accurate.

In a standalone installation without the analysis libraries, downloads work normally and
analysis is skipped.
