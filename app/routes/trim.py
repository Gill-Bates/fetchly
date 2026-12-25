#!/usr/bin/env python3
#
# app/routes/trim.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Audio trimming routes for high-quality segment extraction."""

from __future__ import annotations

import asyncio
import logging
import stat
import uuid
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..audio.naming import apply_bpm_tag
from ..audio.tags import read_ffmpeg_stderr_tail, stop_ffmpeg_process
from ..auth.rate_limit import rate_limit
from ..integrations.lalal.policy import (
    LALAL_MAX_DURATION_MINUTES,
    LALAL_MAX_DURATION_SECONDS,
)
from ..runtime.governor import governor
from ..utils.db import DOWNLOADABLE_STATUSES, get_job
from ..utils.duration import format_seconds, round_seconds
from ..utils.fs import (
    AUDIO_SOURCE_EXTENSIONS,
    TRIM_ID_RE,
    exclusive_file_lock,
    job_dir,
    path_is_file,
    trim_wav_files,
    trim_wav_name,
)
from ..workers.worker import sanitize_filename
from .auth import require_user_json

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/trim", tags=["trim"])

_resolve_job_path: Callable[[str | None], Path] | None = None


_MAX_TRIM_SECONDS = 10_000_000.0


class TrimRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    # le= keeps round(x * 1000) finite; ~115 days is far beyond any real track.
    start: float = Field(ge=0, le=_MAX_TRIM_SECONDS, description="Start time in seconds")
    end: float = Field(gt=0, le=_MAX_TRIM_SECONDS, description="End time in seconds")


class TrimResponse(BaseModel):
    ok: bool
    cached: bool
    trim_id: str
    duration: float
    file: str


def init_trim(
    resolve_job_path_func: Callable[[str | None], Path],
) -> None:
    global _resolve_job_path
    _resolve_job_path = resolve_job_path_func


def _require_init() -> Callable[[str | None], Path]:
    if _resolve_job_path is None:
        raise RuntimeError("Trim module not initialized: call init_trim() first")
    return _resolve_job_path


async def _trim_is_ready(path: Path) -> bool:
    try:
        result = await asyncio.to_thread(path.stat)
    except FileNotFoundError:
        return False
    return stat.S_ISREG(result.st_mode) and result.st_size > 0


def _validate_trim_id(trim_id: str) -> str:
    if not TRIM_ID_RE.fullmatch(trim_id):
        raise HTTPException(status_code=400, detail={"error": "Invalid trim_id format"})
    return trim_id


async def _delete_trim_files(output_dir: Path, trim_id: str | None) -> int:
    def _delete() -> int:
        if trim_id is not None:
            trim_path = output_dir / trim_wav_name(trim_id)
            if trim_path.is_file():
                trim_path.unlink(missing_ok=True)
                return 1
            return 0

        deleted = 0
        for trim_path in trim_wav_files(output_dir):
            trim_path.unlink(missing_ok=True)
            deleted += 1
        return deleted

    return await asyncio.to_thread(_delete)


def _duration_validation_error(end: float, raw_duration: object) -> JSONResponse | None:
    """Return a boundary error when *end* exceeds the known track duration."""
    duration = round_seconds(raw_duration)
    if duration is None or end <= duration:
        return None

    return JSONResponse(
        status_code=400,
        content={"error": (f"End time ({format_seconds(end)}s) exceeds track duration ({format_seconds(duration)}s)")},
    )


@router.post("/{job_id}", response_model=None, dependencies=[Depends(rate_limit("10/minute"))])
async def trim_audio(
    job_id: uuid.UUID,
    body: TrimRequest,
    _user: str = Depends(require_user_json),
) -> TrimResponse | JSONResponse:
    """Trim an audio file to the requested start and end times."""
    resolve_job_path = _require_init()

    start = body.start
    end = body.end

    # Use the same millisecond quantisation for validation, cache identity,
    # and ffmpeg so equal trim IDs always mean equal media ranges.
    start_ms = round(start * 1000)
    end_ms = round(end * 1000)
    start = start_ms / 1000
    end = end_ms / 1000

    if end <= start:
        return JSONResponse(status_code=400, content={"error": "End time must be after start time"})

    duration_ms = end_ms - start_ms
    duration = duration_ms / 1000
    if duration_ms < 1000:
        return JSONResponse(status_code=400, content={"error": "Selection too short (minimum 1 second)"})

    if duration_ms > LALAL_MAX_DURATION_SECONDS * 1000:
        return JSONResponse(
            status_code=400,
            content={"error": f"Selection too long (maximum {LALAL_MAX_DURATION_MINUTES} minutes)"},
        )

    job_id_str = str(job_id)
    job = await asyncio.to_thread(get_job, job_id_str)
    if not job:
        return JSONResponse(status_code=404, content={"error": "Job not found"})

    if job["type"] != "audio":
        return JSONResponse(status_code=400, content={"error": "Trim only works with audio jobs"})

    if job["status"] not in DOWNLOADABLE_STATUSES:
        return JSONResponse(status_code=400, content={"error": "Job not ready"})

    # get_job() selects every current jobs column, including duration_seconds.
    if duration_error := _duration_validation_error(end, job["duration_seconds"]):
        return duration_error

    raw_filename = job["filename"]
    try:
        source_path = resolve_job_path(raw_filename)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})

    if not await path_is_file(source_path):
        return JSONResponse(status_code=404, content={"error": "Source file not found"})

    if source_path.suffix.lower() not in AUDIO_SOURCE_EXTENSIONS:
        return JSONResponse(status_code=400, content={"error": "Not an audio file"})

    output_dir = job_dir(job_id_str)
    await asyncio.to_thread(output_dir.mkdir, parents=True, exist_ok=True)

    trim_id = f"{start_ms}_{end_ms}"
    lock_file = output_dir / f".trim_{trim_id}.lock"

    # WAV (PCM re-encode, not stream copy) for broad Lalal compatibility.
    out_file = output_dir / trim_wav_name(trim_id)
    temp_file = output_dir / f"trim_{uuid.uuid4().hex}.wav.tmp"

    # -ss after -i for accurate trims.
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(source_path),
        "-ss",
        str(start),
        "-t",
        str(duration),
        "-vn",  # No video
        "-acodec",
        "pcm_s16le",  # PCM 16-bit for WAV
        "-f",
        "wav",  # Explicit format (required for .tmp extension)
        str(temp_file),
    ]

    timeout = min(300, max(30, int(duration * 2)))

    try:
        async with exclusive_file_lock(lock_file):
            if await _trim_is_ready(out_file):
                logger.info("Trim cache hit: %s", out_file.name)
                return TrimResponse(
                    ok=True,
                    cached=True,
                    trim_id=trim_id,
                    duration=duration,
                    file=out_file.name,
                )

            async with governor.transcode_semaphore:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                )
                assert proc.stderr is not None  # noqa: S101 - stderr=PIPE above guarantees the stream
                stderr = bytearray()
                stderr_reader = asyncio.create_task(read_ffmpeg_stderr_tail(proc.stderr, stderr))
                try:
                    async with asyncio.timeout(timeout):
                        await proc.wait()
                        await stderr_reader
                except TimeoutError:
                    return JSONResponse(status_code=500, content={"error": "Trim operation timed out"})
                finally:
                    try:
                        if proc.returncode is None:
                            await stop_ffmpeg_process(proc)
                    finally:
                        stderr_reader.cancel()
                        await asyncio.gather(stderr_reader, return_exceptions=True)

                if proc.returncode != 0:
                    err_text = (stderr.decode(errors="replace") if stderr else "unknown error").strip()
                    logger.error("FFmpeg trim failed: %.4000s", err_text)
                    return JSONResponse(status_code=500, content={"error": "Trim operation failed"})

                if not await _trim_is_ready(temp_file):
                    return JSONResponse(status_code=500, content={"error": "Trim operation produced no audio"})
                await asyncio.to_thread(temp_file.replace, out_file)  # atomic
                logger.info("Trimmed audio: %s (%.2fs - %.2fs)", out_file.name, start, end)
                return TrimResponse(
                    ok=True,
                    cached=False,
                    trim_id=trim_id,
                    duration=duration,
                    file=out_file.name,
                )

    except BlockingIOError:
        await asyncio.sleep(0.5)
        if await _trim_is_ready(out_file):
            logger.info("Trim cache became available after lock contention: %s", out_file.name)
            return TrimResponse(
                ok=True,
                cached=True,
                trim_id=trim_id,
                duration=duration,
                file=out_file.name,
            )
        return JSONResponse(status_code=409, content={"error": "Trim already in progress"})

    except FileNotFoundError:
        logger.error("FFmpeg binary not found while trimming job %s", job_id)
        return JSONResponse(status_code=500, content={"error": "FFmpeg is not installed on the server"})

    except OSError:
        logger.exception("Trim failed for job %s", job_id)
        return JSONResponse(status_code=500, content={"error": "Trim operation failed"})
    finally:
        await asyncio.to_thread(temp_file.unlink, missing_ok=True)


@router.delete("/{job_id}", response_model=None, dependencies=[Depends(rate_limit("30/minute"))])
async def delete_trim(
    job_id: uuid.UUID,
    trim_id: str | None = None,
    _user: str = Depends(require_user_json),
):
    """Delete one trim file (``trim_id``) or all of a job's trim files."""
    _require_init()

    job_id_str = str(job_id)
    output_dir = job_dir(job_id_str)

    if trim_id is not None:
        deleted_count = await _delete_trim_files(output_dir, _validate_trim_id(trim_id))
        if deleted_count:
            logger.info("Deleted trim file: %s", output_dir / trim_wav_name(trim_id))
    else:
        deleted_count = await _delete_trim_files(output_dir, None)
        if deleted_count:
            logger.info("Deleted %d trim file(s) for job %s", deleted_count, job_id_str)

    return {"ok": True, "deleted": deleted_count}


@router.get("/{job_id}/{trim_id}/download", response_model=None, dependencies=[Depends(rate_limit("30/minute"))])
async def download_trim(
    job_id: uuid.UUID,
    trim_id: str,
    _user: str = Depends(require_user_json),
):
    """Download a trimmed WAV file (``trim_id`` format: startMs_endMs)."""
    _require_init()

    trim_id = _validate_trim_id(trim_id)

    job_id_str = str(job_id)
    trim_path = job_dir(job_id_str) / trim_wav_name(trim_id)

    if not await _trim_is_ready(trim_path):
        return JSONResponse(
            status_code=404,
            content={"error": "Trimmed file not found. Please trim again."},
        )

    # Read columns off the row directly: `"video_title" in job` tests a
    # sqlite3.Row's *values*, not its keys, so it is always False.
    job = await asyncio.to_thread(get_job, job_id_str)
    video_title = job["video_title"] if job else None
    bpm = job["bpm"] if job else None
    if video_title:
        base_name = f"{apply_bpm_tag(sanitize_filename(video_title, max_len=100), bpm)}_trimmed"
    else:
        base_name = apply_bpm_tag(f"trimmed_{trim_id}", bpm)
    filename = f"{base_name}.wav"

    return FileResponse(
        path=trim_path,
        filename=filename,
        media_type="audio/wav",
    )
