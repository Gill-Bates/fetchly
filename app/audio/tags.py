#!/usr/bin/env python3
#
# app/audio/tags.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""ID3 tagging for the MP3 files fetchly produces.

Cover and comment are written while the MP3 is transcoded; the tempo usually
arrives later (the analysis runs after the download), so :func:`ensure_bpm_tag`
(blocking) and :func:`ensure_bpm_tag_async` (cancellable from an event loop)
rewrite the finished file in place. All ffmpeg calls use argument lists;
in-place rewrites use a neighboring temp file and replace the target atomically.
"""

import asyncio
import json
import logging
import re
import subprocess
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Any, Final

from .naming import SOURCE_MARKER, bpm_to_int

logger = logging.getLogger(__name__)

COMMENT_TEXT: Final[str] = "Downloaded with Fetchly - https://github.com/Gill-Bates/fetchly"
COVER_FILENAME: Final[str] = "thumbnail.jpg"
COVER_MAX_EDGE: Final[int] = 1280
COVER_FILTER: Final[str] = (
    f"scale=w='min(iw,{COVER_MAX_EDGE})':h='min(ih,{COVER_MAX_EDGE})'"
    ":force_original_aspect_ratio=decrease:force_divisible_by=2,format=yuvj420p"
)
# A thumbnail is a few hundred KB; anything larger is not one worth embedding.
_COVER_MAX_BYTES: Final[int] = 8 * 1024 * 1024
_MAX_TAG_LENGTH: Final[int] = 256
_TAG_TIMEOUT_SECONDS: Final[int] = 120
_ID3V2_VERSION: Final[str] = "3"
# C0/C1 controls and DEL; ffmpeg would write them verbatim into the frame.
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


def mp3_path_for_source(source_path: Path) -> Path:
    """Return the MP3 path for an internal source, e.g. ``a.source.opus`` -> ``a.mp3``."""
    return source_path.parent / f"{source_path.stem.removesuffix(SOURCE_MARKER)}.mp3"


def sanitize_tag_value(value: object, *, max_length: int = _MAX_TAG_LENGTH) -> str:
    """Return *value* as a single-line, length-limited tag text."""
    text = _CONTROL_CHARS.sub(" ", str(value))
    return " ".join(text.split())[:max_length]


def find_cover(job_dir: Path) -> Path | None:
    """Return the job's yt-dlp thumbnail when it is a usable regular file."""
    cover = job_dir / COVER_FILENAME
    try:
        if cover.is_symlink() or not cover.is_file():
            return None
        size = cover.stat().st_size
    except OSError:
        return None
    return cover if 0 < size <= _COVER_MAX_BYTES else None


def build_mp3_transcode_cmd(
    source: Path,
    output: Path,
    *,
    cover: Path | None = None,
    bpm: Any = None,
) -> list[str]:
    """Build the ffmpeg command that makes the tagged MP3 from an audio source.

    Without *cover* no picture is mapped, so a missing or broken thumbnail
    never changes the audio result.
    """
    cmd = ["ffmpeg", "-y", "-i", str(source)]
    if cover is not None:
        cmd += ["-i", str(cover)]
    cmd += ["-map", "0:a:0"]
    if cover is not None:
        cmd += ["-map", "1:v:0"]
    suffix = source.suffix.lower()
    cmd += ["-codec:a", "copy"] if suffix == ".mp3" else ["-codec:a", "libmp3lame", "-q:a", "0"]
    # Ogg containers keep their tags on the audio stream, not on the file.
    cmd += ["-map_metadata", "0:s:a:0" if suffix in {".ogg", ".opus"} else "0"]
    if cover is not None:
        cmd += [
            # Original aspect ratio, both edges capped, never upscaled, even sides;
            # JPEG with yuvj420p, which is what mjpeg accepts.
            "-vf",
            COVER_FILTER,
            "-codec:v",
            "mjpeg",
            "-q:v",
            "3",
            "-metadata:s:v",
            "title=Cover",
            "-metadata:s:v",
            "comment=Cover (front)",
            "-disposition:v",
            "attached_pic",
        ]
    cmd += [
        "-id3v2_version",
        _ID3V2_VERSION,
        "-metadata",
        f"comment={sanitize_tag_value(COMMENT_TEXT)}",
    ]
    tempo = bpm_to_int(bpm)
    if tempo is not None:
        cmd += ["-metadata", f"TBPM={tempo}"]
    return [*cmd, "-f", "mp3", str(output)]


def read_bpm_tag(mp3_path: Path) -> int | None:
    """Return the TBPM already stored in *mp3_path*, or ``None``."""
    cmd = _bpm_probe_command(mp3_path)
    try:
        completed = subprocess.run(cmd, capture_output=True, timeout=_TAG_TIMEOUT_SECONDS, check=True)
        return _parse_bpm_tag(completed.stdout or b"{}")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("Could not read tags of %s: %s", mp3_path.name, exc)
        return None


def _bpm_probe_command(mp3_path: Path) -> list[str]:
    return [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format_tags",
        "-of",
        "json",
        "-i",
        str(mp3_path.absolute()),
    ]


def _parse_bpm_tag(output: bytes) -> int | None:
    tags = (json.loads(output).get("format") or {}).get("tags") or {}
    for key, value in tags.items():
        if str(key).upper() == "TBPM":
            try:
                return int(str(value).strip())
            except ValueError:
                return None
    return None


async def read_bpm_tag_async(mp3_path: Path) -> int | None:
    """Read TBPM through a cancellable ffprobe subprocess."""
    cmd = _bpm_probe_command(mp3_path)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=_TAG_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            await stop_ffmpeg_process(proc)
            raise subprocess.TimeoutExpired(cmd, _TAG_TIMEOUT_SECONDS) from exc
        except BaseException:
            await stop_ffmpeg_process(proc)
            raise
        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, cmd, output=stdout, stderr=stderr)
        return _parse_bpm_tag(stdout or b"{}")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("Could not read tags of %s: %s", mp3_path.name, exc)
        return None


def _bpm_rewrite_plan(mp3_path: Path, bpm: Any) -> tuple[int, Path, list[str]] | None:
    """Resolve the rewrite preconditions of :func:`ensure_bpm_tag`.

    Returns ``(tempo, temp_path, cmd)`` when a rewrite is due, or ``None`` when
    there is no usable tempo, the file is missing, or the tag already matches.
    """
    tempo = bpm_to_int(bpm)
    if tempo is None or not mp3_path.is_file():
        return None
    return _build_bpm_rewrite_plan(mp3_path, tempo, read_bpm_tag(mp3_path))


async def _bpm_rewrite_plan_async(mp3_path: Path, bpm: Any) -> tuple[int, Path, list[str]] | None:
    tempo = bpm_to_int(bpm)
    if tempo is None or not await asyncio.to_thread(mp3_path.is_file):
        return None
    return _build_bpm_rewrite_plan(mp3_path, tempo, await read_bpm_tag_async(mp3_path))


def _build_bpm_rewrite_plan(
    mp3_path: Path,
    tempo: int,
    current_tempo: int | None,
) -> tuple[int, Path, list[str]] | None:
    if current_tempo == tempo:
        return None

    # Independent of the target name, which may already be near the 255-byte limit.
    temp_path = mp3_path.with_name(f".bpm-{uuid.uuid4().hex}.tmp")
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(mp3_path),
        "-map",
        "0",
        "-c",
        "copy",
        "-map_metadata",
        "0",
        "-id3v2_version",
        _ID3V2_VERSION,
        "-write_id3v2",
        "1",
        "-metadata",
        f"TBPM={tempo}",
        "-f",
        "mp3",
        str(temp_path),
    ]
    return tempo, temp_path, cmd


def _discard_temp(temp_path: Path) -> None:
    """Remove a leftover temp file without masking the error being propagated."""
    try:
        temp_path.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Could not remove temp file %s: %s", temp_path.name, exc)


def _finalize_bpm_rewrite(
    mp3_path: Path,
    temp_path: Path,
    tempo: int,
    returncode: int,
    stderr: bytes,
) -> None:
    """Promote the rewritten temp file to the target or raise on a bad result."""
    if returncode != 0 or not temp_path.is_file() or temp_path.stat().st_size == 0:
        logger.error(
            "ffmpeg BPM tagging failed: %s",
            stderr.decode(errors="replace")[-500:],
        )
        raise RuntimeError("BPM tagging failed")
    temp_path.replace(mp3_path)
    logger.info("Wrote BPM tag %d into %s", tempo, mp3_path.name)


def ensure_bpm_tag(mp3_path: Path, bpm: Any) -> bool:
    """Write TBPM into an existing MP3 unless it already carries that tempo.

    Stream-copies everything (cover, comment, other tags stay), writes a temp
    file and replaces the original atomically. "No usable tempo" writes
    nothing. Returns True when the file was rewritten. Raises RuntimeError or
    OSError on failure, leaving the original untouched.

    Synchronous and blocking; prefer :func:`ensure_bpm_tag_async` from async
    code so cancellation can terminate ffprobe or ffmpeg.
    """
    plan = _bpm_rewrite_plan(mp3_path, bpm)
    if plan is None:
        return False
    tempo, temp_path, cmd = plan
    try:
        try:
            completed = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=_TAG_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.SubprocessError as exc:
            raise RuntimeError(f"BPM tagging failed: {exc}") from exc
        _finalize_bpm_rewrite(mp3_path, temp_path, tempo, completed.returncode, completed.stderr)
    finally:
        _discard_temp(temp_path)
    return True


async def _await_completion(task: asyncio.Task[Any]) -> Any:
    """Keep resource ownership through repeated cancellation until the task finishes."""
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            if not cancelled:
                raise
            break
    try:
        result = task.result()
    except Exception as exc:
        if cancelled:
            raise asyncio.CancelledError from exc
        raise
    if cancelled:
        raise asyncio.CancelledError
    return result


async def read_ffmpeg_stderr_tail(stream: asyncio.StreamReader, tail: bytearray) -> None:
    """Drain ffmpeg stderr while retaining only the last 4 KiB."""
    while chunk := await stream.read(8192):
        tail.extend(chunk)
        if len(tail) > 4096:
            del tail[:-4096]


async def stop_ffmpeg_process(proc: asyncio.subprocess.Process) -> None:
    """Kill and reap ffmpeg or ffprobe before forwarding even repeated cancellation."""
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.kill()
    with suppress(ProcessLookupError):
        await _await_completion(asyncio.create_task(proc.wait()))


async def ensure_bpm_tag_async(mp3_path: Path, bpm: Any) -> bool:
    """Async counterpart of :func:`ensure_bpm_tag`.

    Runs ffprobe and ffmpeg as asyncio subprocesses so cancellation terminates
    the active process instead of leaving it running to the timeout. Cancellation
    is re-raised after the process is reaped and the temp file removed. Spawn
    errors become RuntimeError; the synchronous variant propagates OSError.
    """
    plan = await _bpm_rewrite_plan_async(mp3_path, bpm)
    if plan is None:
        return False
    tempo, temp_path, cmd = plan
    try:
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"BPM tagging failed: {exc}") from exc
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=_TAG_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            # A stuck ffmpeg is a tagging failure, not a cancellation: translate
            # it to RuntimeError so _ensure_mp3 serves the untagged MP3.
            await stop_ffmpeg_process(proc)
            raise RuntimeError("BPM tagging timed out") from exc
        except BaseException:
            # Cancellation (client disconnect, shutdown) or any other failure:
            # reap ffmpeg, then propagate so the request is not silently completed.
            await stop_ffmpeg_process(proc)
            raise
        returncode = proc.returncode if proc.returncode is not None else -1
        await _await_completion(
            asyncio.create_task(
                asyncio.to_thread(_finalize_bpm_rewrite, mp3_path, temp_path, tempo, returncode, stderr or b"")
            )
        )
    finally:
        await _await_completion(asyncio.create_task(asyncio.to_thread(_discard_temp, temp_path)))
    return True
