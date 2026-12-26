# Audio Trimming

Cut a section out of a downloaded audio track on a waveform, without downloading the
source again.

## Trim a track

1. On a finished audio job on the dashboard, open the arrow next to **Download** and
   choose **Trim**.
2. Select the section: click the waveform once for the start and once for the end, or
   adjust the preselected region by dragging it or its handles.
3. Check it with **Play**, **Pause**, and **Loop**.
4. Choose **Download** to get the section as a WAV file.

| Control | Effect |
|---|---|
| Mouse wheel | Zoom |
| ++shift++ + wheel, or drag outside the selection | Move along the track |
| Double-click | Clear the selection and show the whole track |
| ++space++ | Play or pause |
| ++l++ | Loop on or off |
| Arrow keys on a focused handle | Move the handle; hold ++shift++ for larger steps |

## Limits

| Rule | Value |
|---|---|
| Job type | Audio only |
| Job status | File is ready (`done`, `analysis_done`, or `analysis`) |
| Minimum selection | 1 second |
| Maximum selection | 10 minutes |
| Trim requests | 10 per minute |

Trimming the same section again reuses the existing file. If that section is still being
trimmed, you get **Trim already in progress**; try again shortly.

## Output format

The trim is a WAV file, so it is larger than the MP3. It carries no ID3 tags. The file
name includes the detected tempo when one is known (see [BPM Analysis](bpm.md)).

## Trims and stems

In the trim dialog, **A Cappella** and **Instrumental** send only the selected section
to Lalal.ai. This saves Lalal.ai minutes on long recordings. See
[Stem Separation](stems.md).

To script trimming, see the [API endpoints](../api/endpoints.md).
