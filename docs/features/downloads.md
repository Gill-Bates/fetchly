# Downloads

Paste a link, choose **Format** and **Quality**, and submit. The job runs in the
background and the file is kept on your data volume. fetchly uses
[yt-dlp](https://github.com/yt-dlp/yt-dlp) for downloading.

## Supported platforms

All platforms are enabled by default. Each can be disabled under **Settings → Integrations →
Platforms**; its links are then rejected, including queued jobs and retries.

| Platform | Video | Audio | Detected from |
|---|:---:|:---:|---|
| YouTube | :material-check: | :material-check: | `youtube.com`, `youtu.be` |
| TikTok | :material-check: | :material-check: | `tiktok.com` |
| Instagram | :material-check: | :material-check: | `instagram.com` |
| Facebook | :material-check: | :material-check: | `facebook.com`, `fb.watch` (videos, reels, stories, share links) |
| Vimeo | :material-check: | :material-check: | `vimeo.com/<id>`, `player.vimeo.com/video/<id>`, unlisted links with their hash |
| Dailymotion | :material-check: | :material-check: | `dailymotion.com/video/<id>`, `dai.ly/<id>` |
| Reddit | :material-check: | :material-check: | post links (`reddit.com/r/<sub>/comments/<id>`), `redd.it`, `v.redd.it` |
| X | :material-check: | :material-check: | `x.com/<user>/status/<id>`, `twitter.com/<user>/status/<id>` |
| Twitch | :material-check: | :material-check: | clips, `twitch.tv/videos/<id>` |
| SoundCloud | | :material-check: | `soundcloud.com/<artist>/<track>`, `on.soundcloud.com` short links |
| Mixcloud | | :material-check: | `mixcloud.com/<creator>/<show>` |
| Bandcamp | | :material-check: | `<artist>.bandcamp.com/track/<track>` |
| Apple Podcasts | | :material-check: | `podcasts.apple.com/<country>/podcast/<show>/id<n>?i=<episode>` |

Vimeo and Dailymotion accept public single videos only: playlists, channels, showcases,
albums, profile pages, and live events are rejected, and a `?playlist=` parameter is
ignored. They have no cookie import. Vimeo videos are fetched through Vimeo's embed
player, so private and password-protected videos fail, and so do videos whose owner
disallows embedding. Videos that Vimeo serves DRM-protected fail at download.

Reddit, X, and Twitch accept public single items only and have no cookie import:

- **Several videos in one post** (Reddit, X): only the first is downloaded. An X link
  ending in `/video/<n>` selects that video.
- **Reddit:** text and image posts fail, and so do posts that only link to another site.
  Reddit may refuse anonymous requests from your server; such jobs fail. Share links
  (`/s/<code>`) are not supported.
- **X:** profiles, Spaces, broadcasts, and `t.co` links are rejected.
- **Twitch:** live channels are rejected. Subscriber-only VODs fail. A long VOD must finish
  within the [download time limit](../configuration/settings.md); the maximum file size does
  not reliably stop a segmented VOD download.

SoundCloud, Mixcloud, and Bandcamp accept public single tracks and shows only: sets,
albums, playlists, likes, and profile pages are rejected, and so are Bandcamp custom
domains. They have no cookie import. A SoundCloud track that offers only a preview to
signed-out visitors downloads as that 30-second preview; DRM-protected tracks fail.

Apple Podcasts accepts single public episodes only: show, channel, and artist pages are
rejected, and there is no cookie import. The audio file is served by the podcast
publisher's own host, not by Apple. fetchly does not restrict which host that is or where
it redirects, so a publisher can make your server request any address it can reach,
including addresses in your private network. Disable the platform in Settings if that is
not acceptable. Long episodes are bound by the
[download time limit and maximum file size](../configuration/settings.md).

The platform is detected from the URL, and its stored [cookies](cookies.md), if any, are
used. Links from unknown platforms are rejected when you submit them.

## Format selection

| Format | Quality | Result |
|---|---|---|
| Video | **Max** | Best available video and audio |
| Video | **720p** | At most 720p |
| Video | **480p** | At most 480p |
| MP3 | — | Audio only, as MP3 |

### MP3 tags

The MP3 you download is encoded from the stored source and carries ID3v2.3 tags:

| Tag | Content |
|---|---|
| Cover (`APIC`, front cover) | The source's thumbnail (any supported platform), as JPEG with the original aspect ratio, longest edge capped at 1280 px |
| Comment (`COMM`) | `Downloaded with Fetchly - https://github.com/Gill-Bates/fetchly` |
| BPM (`TBPM`) | The detected tempo, see [BPM Analysis](bpm.md#id3-tag-tbpm) |

A source without a usable thumbnail still yields an MP3, just without a cover, and a
failure while tagging is logged and never fails the download. Trim clips are WAV files
and carry no tags; Lalal.ai stems are encoded without Fetchly tags.

### Video output format

**Settings → Processing → Output format → Video output format** (default
**H.264 (Recommended)**) decides what **Max** produces:

| Choice | Result | Trade-off |
|---|---|---|
| **Source** | The platform's best video, not converted unless a watermark is on | May not play on every device |
| **H.264 (Recommended)** | H.264/AAC in MP4 | Up to 1080p on YouTube |
| **H.265 (HEVC)** | HEVC/AAC in MP4 | Needs a device that plays HEVC |
| **AV1** | AV1 video, original audio | Needs a device that plays AV1; slow if the source has to be converted |

**720p** and **480p** always produce H.264/AAC in MP4. A change applies from the next
download that starts, including queued jobs and retries; finished files stay as they are.
See [Video Codecs & Output Format](video-codecs.md) for how to choose.

### Video metadata

**Settings → Processing → Output format → Embed video metadata** (on by default) writes
title, channel, upload date, description, and chapters into video files, as far as the
source provides them. It applies to new downloads only and does not affect MP3 tags.

### Parallel fragments

**Settings → General → Runtime limits → Parallel fragments per download** (`Automatic`
or `1`–`16`) affects sources that are delivered in segments. `Automatic` picks a value
that fits the host and shows it in the list. Raise it on a fast link; lower it if a
platform throttles you. See [Resources & Workers](../configuration/resources.md).

### Video watermark

**Settings → Processing → Watermark → Show Watermark** (off by default)

Burns the fetchly logo into the bottom-right corner of every downloaded **video**, with
the [public hostname](../configuration/settings.md#general) on a second line once one is
set. Audio downloads are not changed.

!!! note "CPU use"
    At **720p** and **480p** the watermark costs next to nothing extra. At **Max** it
    adds a conversion that takes noticeably long for 4K. The file keeps the chosen output
    format. Under **Source**, a codec that cannot be written again becomes H.264 in MP4;
    the job log says so.

#### Your own logo

**Settings → Processing → Watermark → Custom logo**

Drop an SVG or PNG on the field, or click it to choose a file. It replaces the fetchly
logo on videos, and a preview shows the logo in use. The delete button next to it
restores the built-in logo. Your logo is stored on the data volume.

An SVG is converted to PNG in your browser before the upload. It must not contain scripts
or references to external resources, and it needs a `viewBox` or a width and height.

| Requirement | Value |
|---|---|
| Size | 32–4096 px per side, at most 2 MB |
| Aspect ratio | Between 1:10 and 20:1 |
| Transparency | Needs an alpha channel with both transparent and visible pixels |

A logo without transparency is refused, because it would cover the video as a box.

## Title preview

When you submit a link, fetchly spends a few seconds reading title and source details.
If that takes too long, the job is created anyway and the details appear later.

## Duplicate detection

If a running or finished job already exists for the same URL, format, and quality,
fetchly asks before it creates a second one. Failed and cancelled jobs do not count.

## Cancelling and retrying

Use **Cancel** on a queued or running job, and **Retry** on a failed or cancelled one.
Retry uses the same URL, format, and quality. See [Job Dashboard](jobs.md).

## Files on the data volume

Each job has its own folder on the data volume; see
[Storage & Retention](../configuration/storage.md). The name your browser saves can
differ from the name on disk, because a detected [tempo](bpm.md) is added.

## Limits

| Limit | Default | Configure in |
|---|---|---|
| Maximum source download size | 4 GiB | Settings → General → Runtime limits |
| Download timeout | 60 min | Settings → General → Runtime limits |
| Transcode timeout | 120 min | Settings → General → Runtime limits |
| Submit rate | 10/minute | fixed |

**Maximum source download size** caps the file yt-dlp fetches from the platform, not
any file fetchly derives from it afterwards (transcode, trim, watermark). A source
above the limit fails the download.

See [Application Settings](../configuration/settings.md).

## Gated content

Public URLs work signed out. Age- or login-gated content needs an imported browser
session — see [Platform Cookies](cookies.md). A missing, invalid, or expired jar is
skipped rather than failing the job: the download simply runs signed out.

When you paste a URL, the metadata probe tells you early if the source is private or
needs a login. The preview then shows **Login required** with an **Open settings** link
when no cookies are stored for that platform, or **Access still denied** when cookies
exist but the platform rejected it anyway (typically a revoked session; re-import).

!!! note "Standalone installations and YouTube"
    Some YouTube downloads need the `deno` program. The container includes it; in a
    standalone installation, `deno` must be on `PATH`.
