# Video Codecs & Output Format

Choosing a **Video output format** is a trade-off between three things that cannot all be
had at once: **resolution and file size**, **compatibility** (does the file open on the
device you care about?), and **CPU time** (does fetchly have to re-encode?). This page
explains why the trade-off exists and how to pick. The setting itself is described under
[Downloads](downloads.md#video-output-format) and
[Application Settings](../configuration/settings.md#processing).

## The short version

| If you want… | Choose | You give up |
|---|---|---|
| A file that plays everywhere (phone, TV, editor) | **H.264 (Recommended)** | Resolution above 1080p; some file size |
| The highest resolution, untouched, no CPU cost | **Source** | Playback on Apple devices, TVs, editors |
| Smaller MP4 files on devices that support HEVC | **H.265** | Playback on devices without HEVC; CPU time if the source needs encoding |
| The smallest file, and 1440p/2160p | **AV1** | Playback on older/Apple devices; CPU time if the source is not already AV1 |

If you are unsure, stay on **H.264**. It is the default because it is the only choice
whose result never surprises you.

## Why there is a dilemma at all

A video *codec* is the compression scheme inside the file. These codecs differ in
compression efficiency and playback support.

| Codec | Compression efficiency | Playback support | Typical use on platforms |
|---|---|---|---|
| **H.264** (AVC) | Baseline | Universal: every browser, phone, TV, editing suite, hardware decoder | Offered by all four platforms, but on YouTube only up to 1080p |
| **H.265** (HEVC) | More efficient than H.264 at comparable quality | Needs HEVC support in the player and device | Selected when the platform offers an HEVC rendition |
| **VP9** | Roughly 30–40% smaller than H.264 at similar quality | Good in browsers, poor on Apple devices, TVs and in editors | YouTube's high-resolution renditions |
| **AV1** | Smallest, commonly cited as around 50% smaller than H.264 at similar quality | Newest; needs a recent decoder, and hardware support is still uneven | YouTube's high-resolution renditions, where available |

Two facts make this more than a matter of taste:

1. **Platforms decide which codec comes with which resolution.** YouTube encodes H.264
   only up to 1080p. 1440p and 2160p exist exclusively as VP9 or AV1. So "the best
   resolution" and "the most compatible codec" are, on YouTube, mutually exclusive
   properties of the *source*, before fetchly is involved at all.
2. **Better compression costs decoder capability.** The codecs that make files small are
   newer, and older or cheaper devices lack the (hardware) decoders for them. Where a
   device has no hardware decoder, playback either fails outright, stutters, or drains
   the battery.

Instagram, TikTok and Facebook generally serve H.264 already, so for those platforms the
choice matters far less. The trade-off is mostly a YouTube question.

## The four output modes

<div class="grid cards" markdown>

-   **H.264** costs *resolution and size*

    Plays everywhere, almost never needs an encoder, but is capped at 1080p on YouTube
    and produces larger files than the alternatives.

-   **Source** costs *compatibility*

    Highest resolution and no re-encoding, but the result may be VP9 or AV1 in `.webm` /
    `.mkv`, which Apple devices, most TVs and many editors cannot open.

-   **H.265** needs *HEVC playback support*

    Produces HEVC/AAC in MP4. Fetchly copies compatible streams and uses `libx265`
    when the video codec has to change.

-   **AV1** costs *CPU time and compatibility*

    Smallest file at high resolution, but only cheap when the source already offers AV1.
    Otherwise it is re-encoded slowly, and the result has the same reach problem as
    Source.

</div>

### What each mode really does to your file

| | **Source** | **H.264** | **H.265** | **AV1** |
|---|---|---|---|---|
| Resolution | Best the source offers | Up to 1080p on YouTube (best H.264 rendition) | Prefers an HEVC rendition and preserves its resolution | Prefers an AV1 rendition and preserves its resolution |
| File size | Depends on the source codec | Typically larger than H.265 or AV1 | Typically smaller than H.264 | Typically smallest at comparable quality |
| Codec of result | Whatever the platform serves (H.264, VP9, AV1, …) | H.264 + AAC | HEVC + AAC | AV1 + original audio |
| Container | Matches the source streams | `.mp4` | `.mp4` with `hvc1` | Source container (`.webm`, `.mkv`, `.mp4`) |
| CPU cost | Stream copy unless a watermark is enabled | Encodes incompatible streams | Encodes incompatible streams | Often high when source video is not AV1 |
| Playback | Depends on the source streams and container | Broad device support | HEVC support required | AV1 support required |

## Where re-encoding happens (and where it does not)

Fetchly prefers a matching rendition before downloading. It then checks the downloaded
streams against the output format and applies the watermark if enabled.

```mermaid
flowchart TD
    A[Job starts, quality = max] --> B[Download the preferred rendition]
    B --> C{What does the downloaded file need?}
    C -->|Nothing| D[Keep the file]
    C -->|Container or HEVC tag only| E[Remux and copy the streams]
    C -->|Incompatible codec or watermark| F[Encode only the affected streams in one pass]
```

The consequence: **quality is lost only when an encoder runs**, and an encoder runs only
when the source has no rendition in the codec you asked for, or when the
[watermark](downloads.md#video-watermark) is burned in.

## Why there is no "4K H.264" mode

It is a natural question: if 4K exists only as VP9/AV1 and H.264 is the compatible one,
why not convert 4K to H.264? Because it is a bad deal in all three dimensions:

- **Time.** Decoding a 2160p stream and encoding it again takes longer than the download
  did, and needs far more CPU than the remux the other modes get away with.
- **Size.** H.264 is the least efficient of the codecs, so the file comes out much
  larger than the VP9/AV1 original.
- **Quality.** Re-encoding a lossy file is lossy again. The result looks slightly worse
  than the source it came from, at a larger size.

fetchly therefore does not offer it. If you need 4K on a device that only plays H.264,
the practical route is to download under **Source** or **AV1** and transcode on the
device or machine that needs it, with your own settings.

## Choosing: common situations

=== "I just want it to play"

    Use **H.264**. The file opens on phones, TVs, browsers and editors, and no CPU is
    spent on it in the usual case. You get up to 1080p on YouTube, which is enough for
    almost all screens.

=== "I archive, and storage matters"

    Use **AV1** if the videos are YouTube and you play them on a computer or a recent
    device: it is the smallest, and 1440p/2160p sources that are already AV1 cost no
    encode at all. Expect long `transcoding` times for sources that are not AV1, and
    check that your player handles it before committing a whole library.

=== "I want the best picture and will edit or process it"

    Use **Source**. Nothing is re-encoded, so the picture is exactly what the platform
    delivered, in the highest resolution. Check that your editor can open VP9/AV1, or
    convert the file once on your own machine.

=== "I share files with other people"

    Use **H.264**. You cannot know what the recipient's device supports, and a file that
    will not open is worse than a slightly larger one. The file is stored in the
    format you chose at download time, and that is what a recipient gets.

=== "I run fetchly on a small server"

    Prefer **H.264** or **Source**. AV1 can spend many minutes per video in
    `transcoding`, which blocks a transcode slot (see
    [Resources & Workers](../configuration/resources.md)) and delays everything queued
    behind it.

## Notes and caveats

!!! warning "Compatibility is a moving target"
    AV1 hardware decoding on iPhone starts with iPhone 15 Pro and Pro Max. The player
    must also support the file's container. [iPhone 15 Pro technical specifications](https://support.apple.com/en-us/111829)

!!! note "Only new downloads are affected"
    Changing the format never touches finished files. A job downloaded as VP9 stays VP9
    after you switch to H.264. To get an existing video in another format, submit it
    again. See [Downloads](downloads.md#video-output-format).

!!! note "The capped qualities are not affected"
    `medium` (720p) and `small` (480p) always produce H.264/AAC in MP4, whatever this
    setting says. The trade-off on this page applies to `max` only.

!!! note "The watermark costs an encode in every mode"
    Burning in the watermark runs an encoder, but into the mode's own codec, so the
    watermark never changes the format you chose. Under **AV1** that encode is slow. If
    you want a bit-exact **Source** file, switch the watermark off. See
    [Downloads](downloads.md#video-watermark).

## Related

- [Downloads → Video output format](downloads.md#video-output-format): mechanics and yt-dlp sort expressions
- [Application Settings → Processing](../configuration/settings.md#processing): the `download_output_mode` key
- [Job Dashboard](jobs.md): the **Limited playback** marker
- [Troubleshooting](../troubleshooting.md): "Video will not play on my device"
