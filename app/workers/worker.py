#!/usr/bin/env python3
#
# app/workers/worker.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import contextlib
import json
import logging
import os
import queue
import re
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import IO, Any, Final, NamedTuple

from ..audio.naming import SOURCE_MARKER
from ..runtime.bandwidth import bandwidth_gate
from ..runtime.governor import governor
from ..utils.cookie_args import cookie_args_for_jar
from ..utils.cookie_status import cookie_file_is_usable
from ..utils.cookies import default_cookie_file
from ..utils.db import (
    DOWNLOAD_OUTPUT_MODES,
    PROGRESS_STATUSES,
    SETTING_INT_BOUNDS,
    WORKER_OWNED_STATUSES,
    get_job,
    get_settings,
    now_iso,
    setting_default,
    update_job_if_status,
    with_finished_at,
)
from ..utils.duration import round_seconds
from ..utils.fs import AUDIO_SOURCE_EXTENSIONS, jobs_dir
from ..utils.media_info import is_auth_required_error
from ..utils.platform import PLATFORM_COOKIE_FILENAMES, detect_platform
from ..utils.platform_registry import get_platform
from ..utils.platform_state import disabled_platform_message
from ..utils.watermark import VideoWatermark, build_watermark, video_filter_args
from ..utils.youtube import normalize_info_url
from ..utils.ytdlp import FILTERED_EXIT_CODE, LivestreamError, is_upcoming_error, source_args
from .analysis_worker import SubmitResult, submit_analysis

logger = logging.getLogger(__name__)

type Job = tuple[str, str, str, str]
type StatusPayload = dict[str, Any]
type StatusCallback = Callable[[StatusPayload], None]

_BASE_DIR: Path | None = None
_base_dir_lock = threading.Lock()


def _get_base_dir() -> Path:
    """Lazily initialize the per-job output parent (``DATA_DIR/jobs``)."""
    global _BASE_DIR
    with _base_dir_lock:
        if _BASE_DIR is None:
            _BASE_DIR = jobs_dir()
            _BASE_DIR.mkdir(parents=True, exist_ok=True)
        return _BASE_DIR


def _resolve_cookie_file(platform: str) -> Path:
    filename = PLATFORM_COOKIE_FILENAMES.get(platform, "")
    if not filename:
        return Path()

    cookie_path = default_cookie_file(filename)
    try:
        if cookie_path.is_file() and cookie_path.stat().st_mode & 0o077:
            logger.warning("Cookie file %s is group/world accessible", cookie_path)
    except OSError:
        logger.warning("Could not inspect permissions for cookie file %s", cookie_path)
    return cookie_path


def _cookies_args_for_url(url: str) -> list[str]:
    """Return cookie arguments only when a *usable* cookie file exists (see cookie_args)."""
    platform = detect_platform(url)
    if not platform:
        return []

    cookie_path = _resolve_cookie_file(platform)
    args = cookie_args_for_jar(platform, cookie_path)
    if not args and cookie_path.is_file():
        logger.warning(
            "Ignoring unusable cookie file for %s (%s) - downloading without cookies",
            platform,
            cookie_path,
        )
    return args


# Lazily initialized; access via get_job_queue(). maxsize comes from the Governor.
_job_queue: queue.Queue[Job] | None = None
_queue_lock = threading.Lock()


def get_job_queue() -> queue.Queue[Job]:
    global _job_queue
    with _queue_lock:
        if _job_queue is None:
            maxsize = governor.queue_maxsize
            _job_queue = queue.Queue(maxsize=maxsize)
            logger.info(
                "Job queue initialized with maxsize=%d (backpressure %s)",
                maxsize,
                "enabled" if maxsize > 0 else "disabled",
            )
        return _job_queue


# Ids of jobs that currently hold an in-memory queue slot. Persisted rows stay
# ``queued`` until a worker picks them up, so this set tells the backlog refill
# (app/main.py::_fill_download_queue) which rows must not be enqueued twice.
_queued_job_ids: set[str] = set()
_queued_ids_lock = threading.Lock()


def submit_download(job: Job) -> bool:
    """Give *job* an in-memory queue slot.

    Returns True when the job holds a slot (already queued counts as success)
    and False when the queue is full, leaving the persisted ``queued`` row for
    a later refill attempt.
    """
    job_id = job[0]
    with _queued_ids_lock:
        if job_id in _queued_job_ids:
            return True
        try:
            get_job_queue().put_nowait(job)
        except queue.Full:
            return False
        _queued_job_ids.add(job_id)
    return True


def _release_queue_slot(job_id: str) -> None:
    with _queued_ids_lock:
        _queued_job_ids.discard(job_id)


_status_callback: StatusCallback | None = None
_workers_started = False
_worker_lock = threading.Lock()
_shutdown_event = threading.Event()
_worker_threads: list[threading.Thread] = []
_cancel_lock = threading.Lock()
_cancelled_jobs: set[str] = set()
_active_lock = threading.Lock()
_active_processes: dict[str, subprocess.Popen[str]] = {}

# Job ids currently owned by a live worker thread: from the moment its row is
# claimed into "processing" until process_job() returns, including any time
# spent blocked on the transcode semaphore with no subprocess running. Retry
# must not re-enqueue a job while an old attempt still holds this - see
# app/routes/api.py::retry_job, which rejects the retry with 409 while the
# id is present here rather than letting two threads work the same job
# directory at once (an ABA race: cancel, then retry, while the first attempt
# is still unwinding).
_active_worker_jobs: set[str] = set()
_active_worker_jobs_lock = threading.Lock()


def _mark_job_active(job_id: str) -> None:
    with _active_worker_jobs_lock:
        _active_worker_jobs.add(job_id)


def _mark_job_inactive(job_id: str) -> None:
    with _active_worker_jobs_lock:
        _active_worker_jobs.discard(job_id)


def is_job_active(job_id: str) -> bool:
    """True while a worker thread still owns *job_id*, start to finish."""
    with _active_worker_jobs_lock:
        return job_id in _active_worker_jobs


_COMMAND_POLL_INTERVAL: Final = 1.0
# yt-dlp emits no machine-readable progress by default. --newline plus this
# template makes it print one parseable line per update on stdout; "NA" stands
# in for any value the extractor does not know.
_YTDLP_PROGRESS_MARKER: Final = "FETCHLY_DL"
_YTDLP_PROGRESS_FIELDS: Final = 6
_YTDLP_PROGRESS_TEMPLATE: Final = (
    f"download:{_YTDLP_PROGRESS_MARKER} "
    "%(progress.downloaded_bytes)s %(progress.total_bytes)s "
    "%(progress.total_bytes_estimate)s %(progress.eta)s "
    "%(progress.fragment_index)s %(progress.fragment_count)s"
)
# Bounds for the user-configurable --concurrent-fragments value. The API
# clamps to the same range; this guard also covers values written directly
# into the settings table. 0 ("Automatic") is handled before the clamp.
_MIN_CONCURRENT_FRAGMENTS: Final = 1
_MAX_CONCURRENT_FRAGMENTS: Final = SETTING_INT_BOUNDS["download_concurrent_fragments"][1]
# 0 means "Automatic": the governor sizes the value from the host's CPU quota
# and free memory (app/runtime/governor.py::recommended_concurrent_fragments).
_AUTO_CONCURRENT_FRAGMENTS: Final = 0
# Fallback for an unreadable setting or a failed host probe, not a UI default -
# the stored default is "Automatic" (see app/utils/db.py).
_DEFAULT_CONCURRENT_FRAGMENTS: Final = 3
_OUTPUT_MODE_SOURCE: Final = "source"
_OUTPUT_MODE_UNIVERSAL: Final = "universal"
_OUTPUT_MODE_HEVC: Final = "hevc"
_OUTPUT_MODE_AV1: Final = "av1"
_DEFAULT_OUTPUT_MODE: Final[str] = setting_default("download_output_mode")
_DEFAULT_VIDEO_WATERMARK: Final[bool] = setting_default("video_watermark")
# Watermark-only pass on "max" downloads (otherwise a pure download+remux).
# This encode is the only place a "max" download can lose quality, so the CRF -
# the quality lever, where the preset only trades speed for file size - scales
# with the source. A flat CRF 20 is transparent on a high-bitrate source but
# visibly softens a 240p/150 kbps upload, whose own compression artifacts get
# re-quantized on the way through. Smaller frames are cheap to encode, so they
# also get a slower preset; large ones stay fast to keep the pass affordable.
# (max height, preset, crf), first match wins.
_WATERMARK_X264_LADDER: Final[tuple[tuple[int, str, str], ...]] = (
    (576, "medium", "16"),
    (1080, "fast", "18"),
)
# The compatibility promise, in ffmpeg/ffprobe codec names: H.264 video and
# AAC audio in MP4 is the one combination that plays on Safari and iOS, on
# TVs and in editing software. yt-dlp is asked to pick such a rendition first
# (_COMPATIBLE_FORMAT_SORT below), so the re-encode only ever runs for a source
# that has none.
_COMPATIBLE_VIDEO_CODECS: Final[frozenset[str]] = frozenset({"h264"})
_COMPATIBLE_AUDIO_CODECS: Final[frozenset[str]] = frozenset({"aac"})
_COMPATIBLE_AAC_BITRATE: Final = "192k"
# vcodec before res: a 1080p H.264 rendition beats a 2160p AV1 one. Mirrors
# yt-dlp's own "mp4" preset alias minus its format filter, which would fight
# with the -f expression the caller already passes.
_COMPATIBLE_FORMAT_SORT: Final = "vcodec:h264,lang,quality,res,fps,hdr:12,acodec:aac"
_HEVC_FORMAT_SORT: Final = "vcodec:h265,lang,quality,res,fps,hdr:12,acodec:aac"
# The AV1 target, same idea as above: ffprobe reports the codec as "av1", while
# yt-dlp and RFC 6381 spell it "av01" - a file can arrive labelled either way,
# so both count as "already AV1" and neither is re-encoded.
_AV1_VIDEO_CODECS: Final[frozenset[str]] = frozenset({"av1", "av01"})
# Prefers an AV1 rendition at format-selection time so the encoder below only
# ever runs for a source that has none. No container is forced: AV1 is valid in
# .webm, .mkv and .mp4 alike, so yt-dlp's own choice already fits.
_AV1_FORMAT_SORT: Final = "vcodec:av01,lang,quality,res,fps,hdr:12"

# What each output mode promises about the finished file, consulted by
# _finalize_video_download(). An empty set means "no promise": the stream is
# left exactly as downloaded. "source" appears in neither table for that
# reason - it never re-encodes anything.
_TARGET_VIDEO_CODECS: Final[dict[str, frozenset[str]]] = {
    _OUTPUT_MODE_UNIVERSAL: _COMPATIBLE_VIDEO_CODECS,
    _OUTPUT_MODE_HEVC: frozenset({"hevc", "h265"}),
    _OUTPUT_MODE_AV1: _AV1_VIDEO_CODECS,
}
# AAC accompanies the two MP4 compatibility modes. AV1 keeps the original audio.
_TARGET_AUDIO_CODECS: Final[dict[str, frozenset[str]]] = {
    _OUTPUT_MODE_UNIVERSAL: _COMPATIBLE_AUDIO_CODECS,
    _OUTPUT_MODE_HEVC: _COMPATIBLE_AUDIO_CODECS,
}
# Containers the mode insists on; anything absent keeps the source container.
_TARGET_CONTAINER_SUFFIX: Final[dict[str, str]] = {
    _OUTPUT_MODE_UNIVERSAL: ".mp4",
    _OUTPUT_MODE_HEVC: ".mp4",
}
# ffprobe's codec_name is the spelling used throughout; yt-dlp and RFC 6381 use
# "av01", and "h265" turns up in the wild for what ffmpeg calls "hevc".
_CODEC_ALIASES: Final[dict[str, str]] = {
    "av01": "av1",
    "h265": "hevc",
}

# Beyond 1080p, and whenever the height cannot be read: those sources carry
# enough bitrate of their own that CRF 20 stays transparent, and a 4K frame is
# expensive enough that the cheapest preset is the only affordable one.
_WATERMARK_X264_FALLBACK: Final[tuple[str, str]] = ("veryfast", "20")
# The AV1 counterpart, for the "av1" output mode. libsvtav1's preset is a
# number (0 slowest/best, 13 fastest) and its CRF scale is coarser than
# x264's - roughly 10 points higher for comparable quality - so both ladders
# are tuned separately rather than shared. AV1 encoding is expensive enough
# that even the small-frame rung stays well away from the slow presets.
# (max height, preset, crf), first match wins.
_AV1_LADDER: Final[tuple[tuple[int, str, str], ...]] = (
    (576, "6", "30"),
    (1080, "8", "32"),
)
_AV1_FALLBACK: Final[tuple[str, str]] = ("10", "34")
# The remaining ladders exist for "source" mode: burning in the watermark always
# costs a video encode, and that mode promises the codec it arrived in, so every
# codec a platform can hand us needs its own rung. CRF scales are not comparable
# between encoders (x265 sits ~2 points above x264, VP9's 0-63 scale ~13, VP8
# wants single digits), so the numbers below are per-encoder equivalents of the
# x264 ladder rather than shared values.
_X265_LADDER: Final[tuple[tuple[int, str, str], ...]] = (
    (576, "medium", "18"),
    (1080, "fast", "20"),
)
_X265_FALLBACK: Final[tuple[str, str]] = ("veryfast", "22")
# libvpx has no -preset: speed is -cpu-used (0 slowest .. 5 fastest under
# -deadline good), and honouring -crf at all requires -b:v 0. VP9 is slow enough
# that the large-frame rungs lean hard on cpu-used.
_VP9_LADDER: Final[tuple[tuple[int, str, str], ...]] = (
    (576, "2", "28"),
    (1080, "4", "31"),
)
_VP9_FALLBACK: Final[tuple[str, str]] = ("5", "33")
_VP8_LADDER: Final[tuple[tuple[int, str, str], ...]] = (
    (576, "2", "8"),
    (1080, "3", "10"),
)
_VP8_FALLBACK: Final[tuple[str, str]] = ("4", "12")
_DEFAULT_DOWNLOAD_TIMEOUT_MINUTES: Final[int] = setting_default("download_timeout_minutes")
_DEFAULT_TRANSCODE_TIMEOUT_MINUTES: Final[int] = setting_default("transcode_timeout_minutes")
_DEFAULT_DOWNLOAD_MAX_FILESIZE_GIB: Final[int] = setting_default("download_max_filesize_gib")
# Fast-fail policy shared by the title probe and the download itself.
_YTDLP_FAST_FAIL_ARGS: Final[tuple[str, ...]] = (
    "--socket-timeout",
    "30",
    "--retries",
    "3",
    "--extractor-retries",
    "1",
)


_QUALITY_LABELS: Final[dict[str, str]] = {
    "max": "maxQuality",
    "medium": "mediumQuality",
    "small": "smallQuality",
    "best": "bestQuality",
}
_VIDEO_SOURCE_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {
        ".mp4",
        ".webm",
        ".mkv",
        ".mov",
    }
)


class JobCancelledError(Exception):
    """Raised when a job is explicitly cancelled by user request."""


class JobStillActiveError(Exception):
    """A retry cannot replace an attempt that still owns its resources."""


class ShutdownError(Exception):
    """Raised when a running command fails because the worker is shutting down."""


class JobOwnershipLostError(Exception):
    """Raised when a worker-owned status write fails because the row already
    moved to a state another actor (cancel, retry) wrote.

    Distinct from JobCancelledError: the in-memory cancel marker may not be
    set (or may be for a different attempt), but the conditional writeback
    failing is itself proof this thread no longer owns the job - continuing to
    touch its files would race whichever thread does.
    """


class DownloadRuntimeLimits(NamedTuple):
    download_timeout_seconds: int
    transcode_timeout_seconds: int
    max_filesize_arg: str


def cookies_configured_for(url: str) -> bool:
    """True when a usable cookie file exists for the URL's platform."""
    platform = detect_platform(url)
    if not platform or not PLATFORM_COOKIE_FILENAMES.get(platform):
        return False
    return cookie_file_is_usable(_resolve_cookie_file(platform), platform)


def auth_required_message(url: str, raw: str = "") -> str:
    """Actionable text for a login-gated or private source, cookie-aware."""
    platform = detect_platform(url)
    if not platform or not PLATFORM_COOKIE_FILENAMES.get(platform):
        source = get_platform(platform)
        name = source.name if source else "This platform"
        reason = "password-protected" if "password" in raw.lower() else "private or restricted by its owner"
        return f"{name} does not allow this download: the media is {reason}, and fetchly has no {name} sign-in."
    label = platform.capitalize()
    cookie_path = _resolve_cookie_file(platform)
    if cookie_file_is_usable(cookie_path, platform):
        return (
            f"{label} still denies access with the uploaded cookies. The video may be private "
            f"or the cookies are stale - upload a fresh cookie file under Settings → Integrations."
        )
    action = "Refresh" if cookie_path.is_file() else "Upload"
    return (
        f"{label} requires authentication (private video or login required). "
        f"{action} a cookie file for {label} under Settings → Integrations."
    )


def _user_facing_error(url: str, exc: Exception) -> str:
    """Turn a worker exception into an actionable user-visible message."""
    if isinstance(exc, LivestreamError):
        return str(exc)
    raw = str(exc)
    if "No suitable extractor" in raw:
        return (
            "Job failed: this link does not lead to a supported video. "
            "Open it in a browser and paste the address of the video itself."
        )
    if "No video could be found" in raw or "No media found" in raw:
        return "Job failed: this post has no video."
    if "Account authentication is required" in raw and detect_platform(url) == "reddit":
        return "Job failed: Reddit refused anonymous access, and fetchly has no Reddit sign-in."
    if is_auth_required_error(raw):
        return auth_required_message(url, raw)
    return f"Job failed: {raw[:300]}"


def _download_runtime_limits() -> DownloadRuntimeLimits:
    """Return persisted download/transcode limits with documented fallbacks."""
    try:
        settings = get_settings()
    except Exception:
        logger.warning(
            "Could not read runtime download limits; falling back to defaults",
            exc_info=True,
        )
        return DownloadRuntimeLimits(
            download_timeout_seconds=_DEFAULT_DOWNLOAD_TIMEOUT_MINUTES * 60,
            transcode_timeout_seconds=_DEFAULT_TRANSCODE_TIMEOUT_MINUTES * 60,
            max_filesize_arg=f"{_DEFAULT_DOWNLOAD_MAX_FILESIZE_GIB}G",
        )

    download_timeout_minutes = max(
        1,
        int(settings.get("download_timeout_minutes", _DEFAULT_DOWNLOAD_TIMEOUT_MINUTES)),
    )
    transcode_timeout_minutes = max(
        1,
        int(settings.get("transcode_timeout_minutes", _DEFAULT_TRANSCODE_TIMEOUT_MINUTES)),
    )
    max_filesize_gib = max(
        1,
        int(settings.get("download_max_filesize_gib", _DEFAULT_DOWNLOAD_MAX_FILESIZE_GIB)),
    )
    return DownloadRuntimeLimits(
        download_timeout_seconds=download_timeout_minutes * 60,
        transcode_timeout_seconds=transcode_timeout_minutes * 60,
        max_filesize_arg=f"{max_filesize_gib}G",
    )


def set_status_callback(callback: StatusCallback | None) -> None:
    global _status_callback
    _status_callback = callback


def signal_shutdown() -> None:
    """Set the worker shutdown flag so threads stop accepting new work."""
    _shutdown_event.set()


def cancel_job(job_id: str, *, expected_statuses: tuple[str, ...] | None = None, **fields: Any) -> bool:
    """Persist and mark cancellation together; terminate outside the state lock."""
    with _cancel_lock:
        if expected_statuses is not None and not update_job_if_status(job_id, expected_statuses, **fields):
            return False
        _cancelled_jobs.add(job_id)
        with _active_lock:
            proc = _active_processes.get(job_id)
    if proc is not None:
        _terminate_process(proc, grace_seconds=1.0)
    return True


def requeue_job_if_status(job_id: str, expected_statuses: tuple[str, ...], **fields: Any) -> bool:
    """Serialize retry eligibility and marker cleanup with cancellation and pickup."""
    with _cancel_lock:
        if is_job_active(job_id):
            raise JobStillActiveError(job_id)
        if not update_job_if_status(job_id, expected_statuses, **fields):
            return False
        _cancelled_jobs.discard(job_id)
        return True


def clear_cancellation(job_id: str) -> None:
    """Drop a cancel marker before a job id is put back to work.

    A job cancelled while queued keeps its marker until a worker pops it off,
    so an in-place retry would otherwise be cancelled by that stale marker.
    """
    with _cancel_lock:
        _cancelled_jobs.discard(job_id)


def is_job_cancelled(job_id: str) -> bool:
    with _cancel_lock:
        return job_id in _cancelled_jobs


def _check_cancellation(job_id: str) -> None:
    if is_job_cancelled(job_id):
        raise JobCancelledError(f"Job {job_id} was cancelled")


def _check_shutdown() -> None:
    if _shutdown_event.is_set():
        raise ShutdownError("Shutdown requested")


# Live-progress fields that only ever go out over SSE; jobs has no columns
# for them, so update_job_if_status() must never see them.
_TRANSIENT_STATUS_FIELDS: Final = frozenset({"progress", "eta_seconds"})

# Last live progress per job, so a reloaded page or a plain GET can show the
# percentage without waiting for the next SSE event. Process-local by design:
# nothing is persisted and a restart drops it with the in-flight jobs.
_progress_snapshots: dict[str, dict[str, Any]] = {}
_progress_lock = threading.Lock()


def _record_progress(job_id: str, status: str, extra: dict[str, Any]) -> None:
    with _progress_lock:
        if status not in PROGRESS_STATUSES:
            _progress_snapshots.pop(job_id, None)
            return
        fields = {k: extra[k] for k in _TRANSIENT_STATUS_FIELDS if k in extra}
        if fields:
            _progress_snapshots[job_id] = {"status": status, **fields}
        else:
            # A status change without a percentage drops the previous phase's value.
            snapshot = _progress_snapshots.get(job_id)
            if snapshot is not None and snapshot["status"] != status:
                del _progress_snapshots[job_id]


def get_progress_snapshot(job_id: str, status: str) -> dict[str, Any]:
    """Return the live ``progress``/``eta_seconds`` for a job in *status*, or {}."""
    with _progress_lock:
        snapshot = _progress_snapshots.get(job_id)
        if snapshot is None or snapshot["status"] != status:
            return {}
        return {k: v for k, v in snapshot.items() if k != "status"}


def _emit(job_id: str, status: str, message: str = "", **extra: Any) -> None:
    _record_progress(job_id, status, extra)
    callback = _status_callback
    if callback is None:
        return
    payload = {
        "id": job_id,
        "status": status,
        "message": message,
        "timestamp": now_iso(),
    }
    payload.update(extra)
    try:
        callback(payload)
    except Exception as exc:
        logger.warning("Status callback failed for %s: %s", job_id, exc, exc_info=True)


def _transition_if_status(
    job_id: str,
    expected_statuses: tuple[str, ...],
    status: str,
    message: str = "",
    **extra: Any,
) -> bool:
    """Persist a state change only while the job still holds an expected status.

    Every worker writeback has to be conditional: a cancel or a retry can move
    the row from under a thread that is still working on it, and an
    unconditional update would resurrect the state this worker observed
    (see app/routes/api.py::retry_job, which puts the row back to ``queued``).
    """
    extra = with_finished_at(status, extra)
    updated = update_job_if_status(
        job_id,
        expected_statuses,
        status=status,
        message=message,
        **extra,
    )
    if updated:
        _emit(job_id, status, message, **extra)
        return True

    logger.info(
        "Skipping %s transition for %s because the job state changed before writeback",
        status,
        job_id,
    )
    return False


def _transition_if_processing(job_id: str, status: str, message: str = "", **extra: Any) -> bool:
    """Persist a terminal update only if the job is still in a worker-owned state."""
    return _transition_if_status(job_id, WORKER_OWNED_STATUSES, status, message, **extra)


def _transition_worker_status(job_id: str, status: str, message: str = "", **extra: Any) -> bool:
    """Persist worker-owned in-flight statuses and emit matching status events.

    ``progress``/``eta_seconds`` are SSE-only: there is no column for them, so
    they must reach _emit() but not update_job_if_status().
    """
    persisted_extra = {k: v for k, v in extra.items() if k not in _TRANSIENT_STATUS_FIELDS}
    updated = update_job_if_status(
        job_id,
        WORKER_OWNED_STATUSES,
        status=status,
        message=message,
        **persisted_extra,
    )
    if updated:
        _emit(job_id, status, message, **extra)
        return True
    return False


def _transition_worker_status_or_abort(job_id: str, status: str, message: str = "", **extra: Any) -> None:
    """Like _transition_worker_status(), but raises when the row already moved.

    A False return means a cancel or retry changed the job's status out from
    under this attempt; silently continuing to download/transcode into the
    same job directory would race whichever thread now owns it.
    """
    if not _transition_worker_status(job_id, status, message, **extra):
        raise JobOwnershipLostError(f"Job {job_id} no longer owned by this worker attempt")


def _signal_process_group(proc: subprocess.Popen[str], sig: signal.Signals) -> None:
    """Signal the child's process group.

    Every subprocess here is started with ``start_new_session=True``, which
    makes the child a process-group leader - so the PGID *is* the child PID and
    no os.getpgid() lookup is needed. Skipping it also closes the window where
    the child exits between the lookup and the signal: Popen has not reaped it
    yet, so its PID cannot have been reused.
    """
    if proc.poll() is not None:
        return

    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        return
    except PermissionError:
        logger.debug("Permission denied signalling process group pgid=%s", proc.pid)


def _terminate_process(proc: subprocess.Popen[str], *, grace_seconds: float = 2.0) -> None:
    """Terminate a subprocess group and force-kill it after a grace period.

    All subprocesses in this module use ``start_new_session=True``. This makes
    the child process a process-group leader, so terminating the resolved PGID
    also stops descendants such as yt-dlp's ffmpeg process.
    """
    if proc.poll() is not None:
        return

    _signal_process_group(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=grace_seconds)
        return
    except subprocess.TimeoutExpired:
        pass

    _signal_process_group(proc, signal.SIGKILL)
    try:
        proc.wait(timeout=grace_seconds)
    except subprocess.TimeoutExpired:
        logger.debug("Failed to fully stop subprocess pid=%s", proc.pid)


def _register_active_process(job_id: str, proc: subprocess.Popen[str]) -> None:
    """Register the only subprocess allowed to run for a job."""
    with _active_lock:
        existing = _active_processes.get(job_id)
        if existing is not None and existing.poll() is None:
            raise RuntimeError(f"Job {job_id} already has an active subprocess")
        _active_processes[job_id] = proc


def _unregister_active_process(job_id: str, proc: subprocess.Popen[str]) -> None:
    """Remove a subprocess registration without hiding a newer process."""
    with _active_lock:
        if _active_processes.get(job_id) is proc:
            _active_processes.pop(job_id, None)


def _check_job_alive(job_id: str | None) -> None:
    """Raise if the job was cancelled (when there is one) or shutdown began."""
    if job_id is not None:
        _check_cancellation(job_id)
    _check_shutdown()


@contextlib.contextmanager
def _supervised_process(
    cmd: list[str],
    *,
    job_id: str | None,
    stdout: int,
    bufsize: int = -1,
) -> Iterator[subprocess.Popen[str]]:
    """Run *cmd* under the shared worker subprocess lifecycle.

    Owns the stderr temp file, job registration, the cancel/shutdown checks
    right after start and after the caller's loop, the non-zero exit error,
    error mapping, and termination/cleanup. The caller only drives the wait.
    """
    proc: subprocess.Popen[str] | None = None
    stderr_tmp: IO[str] | None = None
    try:
        # Closed in the matching finally: the handle has to outlive the
        # `with subprocess.Popen(...)` block it is passed into.
        stderr_tmp = tempfile.NamedTemporaryFile(  # noqa: SIM115
            mode="w+", encoding="utf-8", errors="replace", delete=True
        )
        with subprocess.Popen(
            cmd,
            stdout=stdout,
            # Keep stderr in a temp file for diagnostics without PIPE deadlocks.
            stderr=stderr_tmp,
            start_new_session=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=bufsize,
        ) as process:
            proc = process
            try:
                if job_id is not None:
                    _register_active_process(job_id, proc)
                # A cancel request can arrive between Popen and registration.
                _check_job_alive(job_id)

                yield proc

                _check_job_alive(job_id)
                if proc.returncode != 0:
                    _raise_for_failed_command(cmd, proc.returncode, stderr_tmp)
            except Exception:
                if proc.poll() is None:
                    _terminate_process(proc)
                raise
    except JobCancelledError, ShutdownError, RuntimeError:
        raise
    except Exception as exc:
        if _shutdown_event.is_set():
            raise ShutdownError("Shutdown requested") from exc
        logger.exception("Command failed: %s", _redact_urls(" ".join(cmd)))
        # Named, not generic: this is what the user sees, and "ffmpeg not
        # found" is a very different problem from "permission denied".
        raise RuntimeError(f"Command execution failed: {exc}") from exc
    finally:
        if proc is not None and proc.poll() is None:
            _terminate_process(proc)
        if stderr_tmp is not None:
            try:
                stderr_tmp.close()
            except Exception:
                logger.debug("Could not close temporary stderr file", exc_info=True)
        if job_id is not None and proc is not None:
            _unregister_active_process(job_id, proc)


def _remaining_or_timeout(started: float, timeout: int) -> float:
    """Seconds left of *timeout*; raises once the deadline has passed."""
    remaining = timeout - (time.monotonic() - started)
    if remaining <= 0:
        raise RuntimeError(f"Command timed out after {timeout}s")
    return remaining


def _run_cmd(
    cmd: list[str],
    *,
    timeout: int,
    capture_stdout: bool = False,
    job_id: str | None = None,
) -> str:
    logger.debug("Executing command: %s", _redact_urls(" ".join(cmd)))
    _check_job_alive(job_id)

    started = time.monotonic()
    stdout_value = ""
    stdout_collected = False
    with _supervised_process(
        cmd,
        job_id=job_id,
        stdout=subprocess.PIPE if capture_stdout else subprocess.DEVNULL,
    ) as proc:
        while proc.poll() is None:
            _check_job_alive(job_id)
            remaining = _remaining_or_timeout(started, timeout)

            try:
                poll_timeout = min(_COMMAND_POLL_INTERVAL, remaining)
                if capture_stdout:
                    stdout_value, _ = proc.communicate(timeout=poll_timeout)
                    stdout_collected = True
                else:
                    proc.wait(timeout=poll_timeout)
            except subprocess.TimeoutExpired:
                continue

        if capture_stdout and not stdout_collected:
            # The child can exit in the race window between a
            # TimeoutExpired and the next poll(), which ends the loop
            # without any completed communicate(). Drain the pipe once
            # more so callers (ffprobe) do not see an empty result -
            # communicate() resumes from the partially read buffers.
            with contextlib.suppress(subprocess.TimeoutExpired):
                stdout_value, _ = proc.communicate(timeout=_COMMAND_POLL_INTERVAL)

    return stdout_value if capture_stdout else ""


def _parse_ytdlp_number(raw: str) -> float | None:
    """Parse one field of a yt-dlp progress line ("NA" means unknown)."""
    value = raw.strip()
    if not value or value == "NA":
        return None
    try:
        parsed = float(value)
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _parse_ffmpeg_timecode(value: str) -> float | None:
    try:
        hours, minutes, seconds = value.split(":", 2)
        return (int(hours) * 3600) + (int(minutes) * 60) + float(seconds)
    except TypeError, ValueError:
        return None


def _ffmpeg_out_seconds(progress_state: dict[str, str]) -> float | None:
    timecode = str(progress_state.get("out_time") or "").strip()
    if timecode:
        parsed = _parse_ffmpeg_timecode(timecode)
        if parsed is not None:
            return parsed

    for key in ("out_time_us", "out_time_ms"):
        raw = str(progress_state.get(key) or "").strip()
        if not raw:
            continue
        try:
            return float(raw) / 1_000_000.0
        except ValueError:
            continue

    return None


def _redact_urls(text: str) -> str:
    """Strip query strings from URLs in text bound for the log or the UI.

    yt-dlp and ffmpeg quote the failing media URL, and on a CDN that URL
    carries signed access tokens. The path is what makes an error readable;
    the credentials in the query string are not.
    """
    return re.sub(r"(https?://[^\s?]+)\?\S*", r"\1?<redacted>", text)


def _stderr_tail(stderr_tmp: Any, *, limit: int = 800) -> str:
    """Return the tail of a subprocess' captured stderr for error messages."""
    if stderr_tmp is None:
        return ""
    try:
        stderr_tmp.seek(0)
        return _redact_urls(stderr_tmp.read()[-limit:].strip())
    except OSError, ValueError:
        return ""


def _raise_for_failed_command(cmd: list[str], returncode: int | None, stderr_tmp: Any) -> None:
    """Raise a RuntimeError describing a non-zero exit, stderr tail included.

    Shared by _run_cmd() and _run_cmd_streaming() so both report a failed
    ffmpeg/yt-dlp call with the same message the UI stores on the job.
    """
    executable = cmd[0] if cmd else "command"
    stderr_tail = _stderr_tail(stderr_tmp)
    if executable == "yt-dlp" and (returncode == FILTERED_EXIT_CODE or is_upcoming_error(stderr_tail)):
        raise LivestreamError
    if stderr_tail:
        logger.warning(
            "%s failed with exit code %s. stderr tail: %s",
            executable,
            returncode,
            stderr_tail,
        )
        raise RuntimeError(f"{executable} failed with exit code {returncode}: {stderr_tail}")

    raise RuntimeError(f"{executable} failed with exit code {returncode}")


def _read_progress_lines(pipe: Any, target_queue: queue.Queue[str | None]) -> None:
    try:
        for raw_line in iter(pipe.readline, ""):
            try:
                target_queue.put(raw_line.rstrip(), timeout=0.1)
            except queue.Full:
                continue
    finally:
        with contextlib.suppress(queue.Full):
            target_queue.put(None, timeout=0.1)


def _emit_ffmpeg_progress(
    job_id: str,
    *,
    message: str,
    out_seconds: float,
    duration_seconds: float | None,
    started_at: float,
    last_progress: int,
) -> int:
    if duration_seconds is None or duration_seconds <= 0:
        return last_progress

    pct = max(0, min(100, round((out_seconds / duration_seconds) * 100)))
    if pct <= last_progress:
        return last_progress

    eta_seconds: int | None = None
    if 0 < pct < 100:
        elapsed = max(0.0, time.monotonic() - started_at)
        total_estimate = elapsed / (pct / 100.0)
        eta_seconds = max(0, round(total_estimate - elapsed))

    _emit(job_id, "transcoding", message, progress=pct, eta_seconds=eta_seconds)
    return pct


class _DownloadProgress:
    """Turn yt-dlp's per-file counters into one job-wide percentage.

    A video job usually pulls two files (video + audio, merged afterwards),
    each counting from zero, so the percentage is derived from aggregate bytes:
    a finished file's size is folded into a base offset when the next counter
    restarts. Sources that report no size (some fragmented HLS/DASH streams)
    fall back to the fragment count, and emit nothing when even that is missing.
    """

    __slots__ = ("_base_bytes", "_current_bytes", "_job_id", "_last_pct", "_message")

    def __init__(self, job_id: str, message: str) -> None:
        self._job_id = job_id
        self._message = message
        self._base_bytes = 0.0
        self._current_bytes = 0.0
        self._last_pct = -1

    def feed(self, line: str) -> None:
        if not line.startswith(_YTDLP_PROGRESS_MARKER):
            return

        fields = line[len(_YTDLP_PROGRESS_MARKER) :].split()
        if len(fields) != _YTDLP_PROGRESS_FIELDS:
            return

        downloaded = _parse_ytdlp_number(fields[0])
        if downloaded is None:
            return

        total = _parse_ytdlp_number(fields[1]) or _parse_ytdlp_number(fields[2])
        eta = _parse_ytdlp_number(fields[3])
        fragment_index = _parse_ytdlp_number(fields[4])
        fragment_count = _parse_ytdlp_number(fields[5])

        if downloaded < self._current_bytes:
            # The counter restarted: the previous stream finished, so keep its
            # transferred bytes as the floor for everything that follows.
            self._base_bytes += self._current_bytes
        self._current_bytes = downloaded

        fraction = self._fraction(downloaded, total, fragment_index, fragment_count)
        if fraction is None:
            return

        # Capped below 100 while the process runs: a job that reads "100%" but
        # keeps working (merging, or a second stream still to come) is worse
        # than one that sits at 99% for a moment. finish() closes the gap.
        pct = min(99, max(0, int(fraction * 100)))
        if pct <= self._last_pct:
            return
        self._last_pct = pct

        _emit(
            self._job_id,
            "downloading",
            self._message,
            progress=pct,
            eta_seconds=int(eta) if eta is not None else None,
        )

    def _fraction(
        self,
        downloaded: float,
        total: float | None,
        fragment_index: float | None,
        fragment_count: float | None,
    ) -> float | None:
        if total is not None and total > 0:
            overall_total = self._base_bytes + total
            if overall_total > 0:
                return min(1.0, (self._base_bytes + downloaded) / overall_total)
        if fragment_count is not None and fragment_count > 0 and fragment_index is not None:
            return min(1.0, fragment_index / fragment_count)
        return None

    def finish(self) -> None:
        """Emit the closing 100% - only if a percentage was ever shown."""
        if self._last_pct < 0:
            return
        _emit(self._job_id, "downloading", self._message, progress=100, eta_seconds=0)


def _run_ytdlp_download(cmd: list[str], *, job_id: str, message: str) -> None:
    """Run a yt-dlp download command and stream its progress to the client."""
    tracker = _DownloadProgress(job_id, message)
    limits = _download_runtime_limits()
    _run_cmd_streaming(
        cmd,
        timeout=limits.download_timeout_seconds,
        job_id=job_id,
        on_line=tracker.feed,
    )
    tracker.finish()


def _handle_progress_line(job_id: str, line: str, on_line: Callable[[str], None]) -> None:
    """Feed one output line to a progress handler, absorbing handler failures.

    Progress reporting is cosmetic: a handler bug must never abort a download or
    transcode that is otherwise fine.
    """
    try:
        on_line(line)
    except Exception:
        logger.debug("Progress handler failed for job %s", job_id, exc_info=True)


def _run_cmd_streaming(
    cmd: list[str],
    *,
    timeout: int,
    job_id: str,
    on_line: Callable[[str], None],
) -> None:
    """Run *cmd*, feeding every stdout line to *on_line* while it still runs.

    Shared by the ffmpeg transcode and the yt-dlp download. A reader thread
    drains stdout so a full pipe cannot block the child; stderr goes to a temp
    file so its tail can be surfaced without a second pipe to deadlock on.
    """
    logger.debug("Executing command with progress: %s", _redact_urls(" ".join(cmd)))
    _check_job_alive(job_id)

    started = time.monotonic()
    progress_lines: queue.Queue[str | None] = queue.Queue(maxsize=500)
    reader_thread: threading.Thread | None = None

    # Joined after the supervised cleanup: the reader touches only its own pipe
    # and queue, so stderr close and unregister need not wait for it.
    try:
        with _supervised_process(cmd, job_id=job_id, stdout=subprocess.PIPE, bufsize=1) as proc:
            if proc.stdout is not None:
                reader_thread = threading.Thread(
                    target=_read_progress_lines,
                    args=(proc.stdout, progress_lines),
                    daemon=True,
                )
                reader_thread.start()

            while proc.poll() is None:
                _check_job_alive(job_id)
                remaining = _remaining_or_timeout(started, timeout)

                try:
                    line = progress_lines.get(timeout=min(_COMMAND_POLL_INTERVAL, remaining))
                except queue.Empty:
                    continue

                if line is None:
                    continue

                _handle_progress_line(job_id, line, on_line)

            # The child can exit with lines still queued: a command that
            # finishes inside one poll interval would otherwise have its
            # last - and possibly only - progress update dropped. Let the
            # reader finish off the closed pipe first, then drain; the queue
            # is bounded, so this cannot run away.
            if reader_thread is not None:
                reader_thread.join(timeout=_COMMAND_POLL_INTERVAL)
            while True:
                try:
                    pending = progress_lines.get_nowait()
                except queue.Empty:
                    break
                if pending is None:
                    break
                _handle_progress_line(job_id, pending, on_line)
    finally:
        if reader_thread is not None:
            reader_thread.join(timeout=0.2)


def _run_ffmpeg_transcode(
    cmd: list[str],
    *,
    timeout: int,
    job_id: str,
    message: str,
    duration_seconds: float | None,
) -> None:
    started = time.monotonic()
    progress_state: dict[str, str] = {}
    last_progress = -1

    def handle_line(line: str) -> None:
        nonlocal last_progress
        if "=" not in line:
            return

        key, value = line.split("=", 1)
        progress_state[key] = value
        if key != "progress":
            return

        out_seconds = _ffmpeg_out_seconds(progress_state)
        if out_seconds is not None:
            last_progress = _emit_ffmpeg_progress(
                job_id,
                message=message,
                out_seconds=out_seconds,
                duration_seconds=duration_seconds,
                started_at=started,
                last_progress=last_progress,
            )

        if value == "end":
            last_progress = _emit_ffmpeg_progress(
                job_id,
                message=message,
                out_seconds=float(duration_seconds or 0),
                duration_seconds=duration_seconds,
                started_at=started,
                last_progress=last_progress,
            )
        progress_state.clear()

    _run_cmd_streaming(cmd, timeout=timeout, job_id=job_id, on_line=handle_line)

    if duration_seconds and last_progress < 100:
        _emit(job_id, "transcoding", message, progress=100, eta_seconds=0)


_WIN_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)

# Byte budget for the sanitized title. Linux caps a filename at 255 bytes;
# the rest is headroom for the suffixes the stem picks up on the way to disk.
_STEM_MAX_BYTES: Final[int] = 200


def sanitize_filename(name: str, max_len: int = 120, max_bytes: int = _STEM_MAX_BYTES) -> str:
    # Strip control characters (0x00-0x1F, 0x7F) and Windows-reserved chars
    cleaned = re.sub(r"[\x00-\x1f\x7f\\/:*?\"<>|\[\]]", "_", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned or cleaned.upper() in _WIN_RESERVED_NAMES:
        cleaned = "video"
    cleaned = cleaned[:max_len]
    # NAME_MAX is 255 *bytes* on Linux, so a 120-character CJK or Cyrillic
    # title can be three times over the limit while looking short. Everything
    # the callers append afterwards - " (maxQuality)", ".source",
    # ".finalized", the extension - has to fit in the remainder, or the job
    # fails with ENAMETOOLONG on a title the user cannot do anything about.
    while len(cleaned.encode("utf-8")) > max_bytes:
        cleaned = cleaned[:-1]
    return cleaned.rstrip(" .") or "video"


def _quality_label(quality: str) -> str:
    return _QUALITY_LABELS.get((quality or "").lower(), f"{quality}Quality" if quality else "defaultQuality")


def _build_output_stem(job_id: str, url: str, quality: str, media_type: str) -> str:
    try:
        title_raw = _run_cmd(
            [
                "yt-dlp",
                "--no-playlist",
                # Same fast-fail policy as the download itself (see
                # _build_ytdlp_cmd): a blocked source must not hold a worker
                # slot through yt-dlp's default ten-retry storm just to read a
                # title the job can do without.
                *_YTDLP_FAST_FAIL_ARGS,
                *_cookies_args_for_url(url),
                "--get-title",
                *source_args(url),
            ],
            timeout=120,
            capture_stdout=True,
            job_id=job_id,
        ).strip()
    except JobCancelledError, ShutdownError, LivestreamError:
        raise
    # Title fetch falls back after cancel and shutdown are re-raised.
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not fetch video title, using fallback filename: %s", exc)
        title_raw = "video"
    title = sanitize_filename(title_raw)
    if media_type == "audio":
        # Audio is always pulled in its original encoding, so the quality label
        # would say the same thing on every file. Only video has renditions worth naming.
        return title
    return f"{title} ({_quality_label(quality)})"


def _rename_thumbnail(job_dir: Path) -> None:
    for thumb in job_dir.glob("*.jpg"):
        if thumb.name != "thumbnail.jpg":
            thumb.rename(job_dir / "thumbnail.jpg")
            break


def _resolve_concurrent_fragments(value: object) -> int:
    """Turn the stored --concurrent-fragments setting into a usable count.

    A positive value is the user's choice, clamped to the settings API range.
    ``0`` or below selects "Automatic": resolved per download from the host's
    CPU quota and free memory.
    """
    try:
        fragments = int(value)
    except TypeError, ValueError:
        logger.warning(
            "Invalid concurrent-fragments setting %r; using %d",
            value,
            _DEFAULT_CONCURRENT_FRAGMENTS,
        )
        return _DEFAULT_CONCURRENT_FRAGMENTS

    if fragments > _AUTO_CONCURRENT_FRAGMENTS:
        return min(max(fragments, _MIN_CONCURRENT_FRAGMENTS), _MAX_CONCURRENT_FRAGMENTS)

    try:
        automatic = governor.recommended_concurrent_fragments()
    except Exception:
        logger.warning(
            "Could not size concurrent fragments from the host; using %d",
            _DEFAULT_CONCURRENT_FRAGMENTS,
            exc_info=True,
        )
        return _DEFAULT_CONCURRENT_FRAGMENTS

    logger.debug("Automatic concurrent fragments: %d", automatic)
    return automatic


def _output_mode(settings: Mapping[str, Any]) -> str:
    """The stored output mode, validated against the allowed vocabulary.

    The watermark deliberately does not override this. Burning an overlay in
    costs a video encode whatever the mode, but that encode targets the mode's
    own codec - for "source" that is the codec the download arrived in (see
    _target_video_codec), so enabling the watermark no longer silently turns a
    passthrough into H.264.
    """
    mode = str(settings.get("download_output_mode", _DEFAULT_OUTPUT_MODE))
    if mode not in DOWNLOAD_OUTPUT_MODES:
        logger.warning("Unknown download output mode %r; using %r", mode, _DEFAULT_OUTPUT_MODE)
        return _DEFAULT_OUTPUT_MODE
    return mode


def _download_tuning() -> tuple[int, str]:
    """Return ``(concurrent_fragments, output_mode)`` from the settings.

    A failing read falls back to defaults rather than aborting the download.
    """
    try:
        settings = get_settings()
    except Exception:
        logger.warning("Could not read download settings; falling back to defaults", exc_info=True)
        return _DEFAULT_CONCURRENT_FRAGMENTS, _DEFAULT_OUTPUT_MODE

    fragments = _resolve_concurrent_fragments(settings.get("download_concurrent_fragments", _AUTO_CONCURRENT_FRAGMENTS))
    return fragments, _output_mode(settings)


# Explicit, so the tags and chapters yt-dlp embedded survive every re-encode.
_KEEP_METADATA_ARGS = ("-map_metadata", "0", "-map_chapters", "0")


def _embed_video_metadata() -> bool:
    """Return the ``embed_video_metadata`` setting; a failing read keeps the default (on)."""
    try:
        return bool(get_settings().get("embed_video_metadata", True))
    except Exception:
        logger.warning("Could not read the metadata setting; falling back to the default", exc_info=True)
        return True


def _watermark_config() -> tuple[bool, str]:
    """Return ``(enabled, hostname)`` from settings.

    A failing read falls back to defaults rather than aborting the download.
    """
    try:
        settings = get_settings()
    except Exception:
        logger.warning("Could not read watermark settings; falling back to defaults", exc_info=True)
        return _DEFAULT_VIDEO_WATERMARK, ""

    enabled = bool(settings.get("video_watermark", _DEFAULT_VIDEO_WATERMARK))
    return enabled, str(settings.get("public_hostname", "") or "")


def _probe_video_size(path: Path, *, job_id: str | None = None) -> tuple[int, int] | None:
    """Pixel size of the first video stream, or ``None`` when it cannot be read."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height",
        "-of",
        "json",
        str(path),
    ]
    try:
        output = _run_cmd(cmd, timeout=20, capture_stdout=True, job_id=job_id)
        streams = json.loads(output or "{}").get("streams", [])
        width = int(streams[0]["width"])
        height = int(streams[0]["height"])
    except JobCancelledError, ShutdownError:
        raise
    # Probe failure degrades to None after cancel and shutdown are re-raised.
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not read video dimensions of %s: %s", path, exc)
        return None

    return (width, height) if width > 0 and height > 0 else None


def _scaled_size(source: tuple[int, int], target_height: int) -> tuple[int, int]:
    """Output size produced by ``scale=-2:'min(target_height,ih)'``."""
    width, height = source
    out_height = min(target_height, height)
    # -2 rounds the width to the nearest even number, which is what libx264
    # needs and what the badge has to be sized against.
    out_width = max(2, round(width * out_height / height / 2) * 2)
    return out_width, out_height


class _EncoderRecipe(NamedTuple):
    """How to re-encode into one video codec.

    ``speed_flag`` differs by encoder family (``-preset`` for x264/x265/svtav1,
    ``-cpu-used`` for libvpx) and ``extra`` carries whatever else the encoder
    needs to honour ``-crf`` at all, so a caller never has to know which family
    it is talking to.
    """

    encoder: str
    speed_flag: str
    extra: tuple[str, ...]
    ladder: tuple[tuple[int, str, str], ...]
    fallback: tuple[str, str]

    def settings_for(self, height: int | None) -> tuple[str, str]:
        """``(speed, crf)`` for a source this tall; first matching rung wins."""
        if height is not None:
            for max_height, speed, crf in self.ladder:
                if height <= max_height:
                    return speed, crf
        return self.fallback

    def args(self, height: int | None) -> list[str]:
        """The ``-c:v`` argument list for a source this tall."""
        speed, crf = self.settings_for(height)
        return ["-c:v", self.encoder, self.speed_flag, speed, "-crf", crf, *self.extra]


# Every codec fetchly can re-encode *into*. "source" mode picks the entry
# matching what it downloaded, so this set is also what makes a codec
# passthrough-able: anything absent falls back to H.264 (see
# _target_video_codec).
_ENCODER_RECIPES: Final[dict[str, _EncoderRecipe]] = {
    "h264": _EncoderRecipe("libx264", "-preset", (), _WATERMARK_X264_LADDER, _WATERMARK_X264_FALLBACK),
    "hevc": _EncoderRecipe("libx265", "-preset", (), _X265_LADDER, _X265_FALLBACK),
    "av1": _EncoderRecipe("libsvtav1", "-preset", (), _AV1_LADDER, _AV1_FALLBACK),
    "vp9": _EncoderRecipe(
        "libvpx-vp9",
        "-cpu-used",
        ("-b:v", "0", "-deadline", "good", "-row-mt", "1"),
        _VP9_LADDER,
        _VP9_FALLBACK,
    ),
    "vp8": _EncoderRecipe(
        "libvpx",
        "-cpu-used",
        ("-b:v", "0", "-deadline", "good"),
        _VP8_LADDER,
        _VP8_FALLBACK,
    ),
}


def _normalize_codec(codec: str) -> str:
    return _CODEC_ALIASES.get(codec, codec)


def _watermark_x264_settings(height: int | None) -> tuple[str, str]:
    """``(preset, crf)`` for an x264 pass on a source this tall."""
    return _ENCODER_RECIPES["h264"].settings_for(height)


def _target_video_codec(output_mode: str, source_codec: str) -> str:
    """Which video codec the finished file must carry.

    "universal", "hevc" and "av1" name their target outright. "source" keeps whatever
    arrived - the watermark still forces an encode, but into the source's own
    codec, so the mode's promise survives the overlay. A codec fetchly has no
    encoder for falls back to H.264, which is also why the caller moves such a
    file into MP4: its original container may not accept H.264.
    """
    if output_mode == _OUTPUT_MODE_UNIVERSAL:
        return "h264"
    if output_mode == _OUTPUT_MODE_HEVC:
        return "hevc"
    if output_mode == _OUTPUT_MODE_AV1:
        return "av1"

    normalized = _normalize_codec(source_codec)
    if normalized in _ENCODER_RECIPES:
        return normalized
    logger.info(
        "No encoder for source codec %r; the watermark pass falls back to H.264/MP4",
        source_codec or "unknown",
    )
    return "h264"


def _resolve_watermark(
    source: Path,
    *,
    job_id: str,
    target_height: int | None = None,
    size: tuple[int, int] | None = None,
) -> VideoWatermark | None:
    """Badge sized for what ``source`` will become, or ``None``.

    ``target_height`` is the transcode's cap; omit it for a source-resolution
    file. ``size`` skips the probe when the caller has already read it. ``None``
    when the watermark is off or the size cannot be read - a download is never
    failed over a missing badge.
    """
    enabled, hostname = _watermark_config()
    if not enabled:
        return None

    if size is None:
        size = _probe_video_size(source, job_id=job_id)
    if size is None:
        return None
    if target_height is not None:
        size = _scaled_size(size, target_height)

    return build_watermark(video_width=size[0], video_height=size[1], hostname=hostname)


def _stream_format(path: Path, *, job_id: str | None = None) -> tuple[str, str, str]:
    """Return the video codec, audio codec and video sample-entry tag.

    Empty strings where a stream is absent or unreadable; the callers treat
    "unknown" as "not compatible", which costs a re-encode rather than
    shipping a file that silently will not play.
    """
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,codec_name,codec_tag_string",
        "-of",
        "json",
        str(path),
    ]
    try:
        data = json.loads(_run_cmd(cmd, timeout=20, capture_stdout=True, job_id=job_id) or "{}")
    except JobCancelledError, ShutdownError:
        raise
    # Probe failure degrades to empty codecs after cancel and shutdown are re-raised.
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not read stream codecs of %s: %s", path, exc)
        return "", "", ""

    codecs = {"video": "", "audio": ""}
    video_tag = ""
    for stream in data.get("streams", []):
        kind = stream.get("codec_type")
        if kind in codecs and not codecs[kind]:
            codecs[kind] = str(stream.get("codec_name") or "")
            if kind == "video":
                video_tag = str(stream.get("codec_tag_string") or "")
    return codecs["video"], codecs["audio"], video_tag


def _finalize_video_download(
    job_id: str,
    video: Path,
    *,
    output_mode: str,
    transcode_timeout_seconds: int,
) -> Path:
    """Apply the watermark and/or the output mode to a "max" file.

    "max" downloads and remuxes without an encoder, so this is the one pass
    that can run afterwards - and the one place a max download can lose
    quality. It therefore does the least work that satisfies both settings:

    * nothing at all when the file already is what was asked for (the common
      case: the target rendition was picked at download time, and always in
      "source" mode),
    * audio only (``-c:v copy``) when just the audio codec is off target,
    * a stream copy when an H.265 file only needs the ``hvc1`` sample entry,
    * a video encode when the watermark has to be burned in or the video codec
      is off target - never twice, the overlay rides along in that pass.

    Returns the finished file, which may have a new suffix when the mode forced
    another container.
    """
    size = _probe_video_size(video, job_id=job_id)
    # Probed once here and handed to the badge (which sizes itself in output
    # pixels) and the encoder ladder below.
    watermark = _resolve_watermark(video, job_id=job_id, size=size)
    video_codec, audio_codec, video_tag = _stream_format(video, job_id=job_id)

    target_video_codecs = _TARGET_VIDEO_CODECS.get(output_mode, frozenset())
    target_audio_codecs = _TARGET_AUDIO_CODECS.get(output_mode, frozenset())

    needs_video_conversion = bool(target_video_codecs) and video_codec not in target_video_codecs
    needs_video_encode = watermark is not None or needs_video_conversion
    needs_audio_encode = bool(audio_codec) and bool(target_audio_codecs) and (audio_codec not in target_audio_codecs)
    target_suffix = _TARGET_CONTAINER_SUFFIX.get(output_mode)
    needs_container_change = bool(target_suffix and video.suffix.lower() != target_suffix)
    hevc_output = output_mode == _OUTPUT_MODE_HEVC
    needs_hevc_tag = hevc_output and video_tag != "hvc1"
    required_conversion = needs_video_conversion or needs_audio_encode or needs_container_change or needs_hevc_tag
    if watermark is None and not required_conversion:
        return video

    target_codec = _target_video_codec(output_mode, video_codec)

    messages = []
    if watermark is not None:
        messages.append("watermark")
    if required_conversion:
        conversion_labels = {_OUTPUT_MODE_HEVC: "H.265 output", _OUTPUT_MODE_AV1: "AV1 conversion"}
        messages.append(conversion_labels.get(output_mode, "compatibility"))
    message = f"Applying {' and '.join(messages)}"

    duration_seconds = _probe_media(video, "video", job_id=job_id)[2]
    _transition_worker_status(
        job_id,
        "transcoding",
        "Waiting for transcode slot",
        progress=0,
        eta_seconds=None,
    )

    height = size[1] if size else None
    video_args = _ENCODER_RECIPES[target_codec].args(height) if needs_video_encode else ["-c:v", "copy"]
    audio_args = ["-c:a", "aac", "-b:a", _COMPATIBLE_AAC_BITRATE] if needs_audio_encode else ["-c:a", "copy"]

    # Source and AV1 keep their container so an original Opus track can stay in WebM.
    suffix = target_suffix or video.suffix
    if output_mode == _OUTPUT_MODE_SOURCE and needs_video_encode and target_codec != _normalize_codec(video_codec):
        # The no-encoder fallback in _target_video_codec fired: this stream is
        # about to become H.264, which the original container may not accept.
        # Scoped to "source" because that is the only mode whose container
        # follows the source codec rather than its own target.
        suffix = ".mp4"
    out = video.with_name(f"{video.stem}.finalized{suffix}")

    try:
        with governor.transcode_semaphore_sync:
            _check_job_alive(job_id)
            _transition_worker_status_or_abort(job_id, "transcoding", message, progress=0, eta_seconds=None)
            _run_ffmpeg_transcode(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(video),
                    *(["-i", str(watermark.path)] if watermark else []),
                    *video_filter_args(watermark),
                    *_KEEP_METADATA_ARGS,
                    *video_args,
                    *audio_args,
                    *(["-tag:v", "hvc1"] if hevc_output else []),
                    "-progress",
                    "pipe:1",
                    "-nostats",
                    str(out),
                ],
                timeout=transcode_timeout_seconds,
                job_id=job_id,
                message=message,
                duration_seconds=duration_seconds,
            )
        _check_cancellation(job_id)
        # ffmpeg exiting 0 is not proof that it wrote a usable file, and the
        # input here is a verified download: never replace it with something
        # unchecked.
        if not out.is_file() or out.stat().st_size == 0:
            raise RuntimeError(f"Post-processing produced no usable output: {out}")
        # Identical to `video` when the container did not change.
        final = video.with_name(f"{video.stem}{suffix}")
        # Rename into place first, drop the old container second: an
        # interruption between the two leaves a usable file either way.
        out.replace(final)
        if final != video:
            video.unlink(missing_ok=True)
        return final
    except JobCancelledError, ShutdownError, JobOwnershipLostError:
        raise
    except Exception:
        if required_conversion:
            raise
        logger.warning(
            "Could not apply optional watermark to %s; keeping the untouched download",
            video,
            exc_info=True,
        )
        return video
    finally:
        try:
            out.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Could not remove temp file %s: %s", out, exc)


def _build_ytdlp_cmd(
    url: str,
    output_template: str,
    *,
    media_type: str,
    quality: str,
    lossless_audio: bool = False,
    concurrent_fragments: int | None = None,
    output_mode: str | None = None,
    embed_metadata: bool | None = None,
) -> list[str]:
    """Build a yt-dlp command for the requested media type and quality.

    ``quality`` is ``"max"`` for best quality, otherwise a capped transcode
    path. ``lossless_audio`` downloads the source audio without re-encoding.
    ``concurrent_fragments`` and ``output_mode`` come from the caller's single
    settings read; omitted values are read here. ``embed_metadata`` adds
    ``--embed-metadata`` to video downloads (audio-only platforms always get it).
    """
    if embed_metadata is None:
        embed_metadata = _embed_video_metadata()
    if concurrent_fragments is None or output_mode is None:
        tuned_fragments, tuned_mode = _download_tuning()
        concurrent_fragments = tuned_fragments if concurrent_fragments is None else concurrent_fragments
        output_mode = tuned_mode if output_mode is None else output_mode
    runtime_limits = _download_runtime_limits()
    cmd = [
        "yt-dlp",
        "--no-playlist",
        # Progress on discrete lines instead of one carriage-return-rewritten
        # line, so it survives being read from a pipe (see _DownloadProgress).
        "--newline",
        "--progress-template",
        _YTDLP_PROGRESS_TEMPLATE,
        "--max-filesize",
        runtime_limits.max_filesize_arg,
        # Parallel fragment downloads for DASH/HLS sources; ignored for
        # progressive single-file downloads.
        "--concurrent-fragments",
        str(concurrent_fragments),
        # Fast-fail: a blocked source must not tie up a worker slot in yt-dlp's
        # default retry storm (10 download + 10 fragment retries with backoff).
        *_YTDLP_FAST_FAIL_ARGS,
        "--fragment-retries",
        "3",
        *_cookies_args_for_url(url),
        "--write-thumbnail",
        "--convert-thumbnails",
        "jpg",
        "-o",
        output_template,
    ]
    if media_type == "audio":
        if lossless_audio:
            # Best audio, no re-encode - keeps the original codec.
            cmd.extend(["-f", "ba/b", "-x"])
            source = get_platform(detect_platform(url))
            if source is not None and source.audio_only:
                # Artist and title for the served MP3; a stream copy, no re-encode.
                cmd.append("--embed-metadata")
        else:
            cmd.extend(
                [
                    "-f",
                    "ba/b",
                    "--extract-audio",
                    "--audio-format",
                    "mp3",
                    "--audio-quality",
                    "0",
                ]
            )
    elif quality == "max":
        cmd.extend(["-f", "bv*+ba/b"])
        if embed_metadata:
            cmd.append("--embed-metadata")
        if output_mode == _OUTPUT_MODE_UNIVERSAL:
            # The cheap half of the compatibility promise: sorting vcodec ahead
            # of resolution picks the 1080p H.264 rendition over a 2160p
            # VP9/AV1 one, so the file needs no encoder at all. Only a source
            # with no H.264 rendition falls through to the transcode in
            # _finalize_video_download().
            cmd.extend(
                [
                    "-S",
                    _COMPATIBLE_FORMAT_SORT,
                    "--merge-output-format",
                    "mp4",
                    # Lossless: rewraps into MP4 only if the merge picked another
                    # container, and is a no-op when it did not.
                    "--remux-video",
                    "mp4",
                ]
            )
        elif output_mode == _OUTPUT_MODE_HEVC:
            cmd.extend(["-S", _HEVC_FORMAT_SORT])
        elif output_mode == _OUTPUT_MODE_AV1:
            # Same trick for the AV1 target: an existing AV1 rendition costs
            # nothing, and only a source without one reaches libsvtav1. The
            # container is left to yt-dlp, because AV1 is at home in .webm and
            # .mkv as much as in .mp4.
            cmd.extend(["-S", _AV1_FORMAT_SORT])
        # In "source" mode there is deliberately no --merge-output-format and
        # no -S: yt-dlp then keeps the streams in the container they belong in
        # (.webm for VP9/Opus, .mkv for AV1), so the download stays a pure
        # remux and the extension does not lie about what is inside.
    else:
        cmd.extend(["-f", "bv*[height<=720]+ba/b", "--merge-output-format", "mp4"])
        if embed_metadata:
            cmd.append("--embed-metadata")
    cmd.extend(source_args(url))
    return cmd


def _find_audio_source(job_dir: Path, stem: str) -> Path | None:
    """Find the original-audio source; its extension depends on the source."""
    for ext in sorted(AUDIO_SOURCE_EXTENSIONS):
        source = job_dir / f"{stem}{SOURCE_MARKER}{ext}"
        if source.is_file():
            return source
    # Case-insensitive fallback; sorted so several candidates resolve the same way.
    for candidate in sorted(job_dir.glob(f"{stem}{SOURCE_MARKER}.*")):
        if candidate.is_file() and candidate.suffix.lower() in AUDIO_SOURCE_EXTENSIONS:
            return candidate
    return None


def _find_video_source(job_dir: Path, stem: str, *, marker: str = "") -> Path | None:
    pattern = f"{stem}{marker}.*"
    for candidate in sorted(job_dir.glob(pattern)):
        if not candidate.is_file():
            continue
        if candidate.suffix.lower() in _VIDEO_SOURCE_EXTENSIONS:
            return candidate
    return None


def _download_media(job_id: str, url: str, *, quality: str, media_type: str) -> Path:
    _check_job_alive(job_id)
    # Built from the global jobs root (_get_base_dir() -> fs.jobs_dir()), not the
    # fs.job_dir() helper: job_id is an already-canonical uuid4 from api.py, so
    # job_dir() would only add a ValueError path for an id that cannot be invalid here.
    job_dir = _get_base_dir() / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    clean_url = normalize_info_url(url)
    stem = _build_output_stem(job_id, clean_url, quality, media_type)
    # One settings read per job: the yt-dlp format order and the finalization
    # pass must agree on the output mode even if a setting changes mid-download.
    concurrent_fragments, output_mode = _download_tuning()
    embed_metadata = _embed_video_metadata()
    if media_type == "audio":
        audio_message = "Downloading original audio"
        _transition_worker_status_or_abort(job_id, "downloading", audio_message)
        cmd = _build_ytdlp_cmd(
            clean_url,
            str(job_dir / f"{stem}{SOURCE_MARKER}.%(ext)s"),
            media_type=media_type,
            quality=quality,
            lossless_audio=True,
            concurrent_fragments=concurrent_fragments,
            output_mode=output_mode,
        )
        _check_cancellation(job_id)
        _run_ytdlp_download(cmd, job_id=job_id, message=audio_message)
        _check_cancellation(job_id)
        _rename_thumbnail(job_dir)

        source_file = _find_audio_source(job_dir, stem)
        if source_file is None:
            raise RuntimeError(f"Audio source file not found in {job_dir}")

        return source_file

    if quality == "max":
        transcode_timeout = _download_runtime_limits().transcode_timeout_seconds
        max_message = "Downloading best video+audio"
        _transition_worker_status_or_abort(job_id, "downloading", max_message)
        cmd = _build_ytdlp_cmd(
            clean_url,
            str(job_dir / f"{stem}.%(ext)s"),
            media_type=media_type,
            quality=quality,
            concurrent_fragments=concurrent_fragments,
            output_mode=output_mode,
            embed_metadata=embed_metadata,
        )
        _check_cancellation(job_id)
        _run_ytdlp_download(cmd, job_id=job_id, message=max_message)
        _check_cancellation(job_id)
        _rename_thumbnail(job_dir)

        downloaded = job_dir / f"{stem}.mp4"
        if not downloaded.is_file():
            # Without the compatibility promise the container is whatever the
            # streams belong in (.webm, .mkv), so the name is not known ahead.
            found_out = _find_video_source(job_dir, stem)
            if found_out is None:
                raise RuntimeError(f"Downloaded video file not found in {job_dir}")
            downloaded = found_out

        return _finalize_video_download(
            job_id,
            downloaded,
            output_mode=output_mode,
            transcode_timeout_seconds=transcode_timeout,
        )

    out = job_dir / f"{stem}.mp4"

    _check_cancellation(job_id)
    source_message = "Downloading source for transcoding"
    _transition_worker_status_or_abort(job_id, "downloading", source_message)
    _run_ytdlp_download(
        _build_ytdlp_cmd(
            clean_url,
            str(job_dir / f"{stem}{SOURCE_MARKER}.%(ext)s"),
            media_type=media_type,
            quality=quality,
            concurrent_fragments=concurrent_fragments,
            output_mode=output_mode,
            embed_metadata=embed_metadata,
        ),
        job_id=job_id,
        message=source_message,
    )
    _rename_thumbnail(job_dir)

    source_video = _find_video_source(job_dir, stem, marker=SOURCE_MARKER)
    if source_video is None:
        raise RuntimeError(f"Video source file not found in {job_dir}")

    _check_job_alive(job_id)
    target_height = 720 if quality == "medium" else 480
    scale = f"scale=-2:'min({target_height},ih)'"  # cap height, never upscale
    transcode_message = f"Transcoding to {quality}"
    _, _, source_duration_seconds = _probe_media(source_video, media_type, job_id=job_id)
    # Folded into the transcode below rather than a pass of its own.
    watermark = _resolve_watermark(source_video, job_id=job_id, target_height=target_height)
    _transition_worker_status(
        job_id,
        "transcoding",
        "Waiting for transcode slot",
        progress=0,
        eta_seconds=None,
    )

    try:
        with governor.transcode_semaphore_sync:
            _check_job_alive(job_id)
            _transition_worker_status_or_abort(job_id, "transcoding", transcode_message, progress=0, eta_seconds=None)
            _run_ffmpeg_transcode(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(source_video),
                    *(["-i", str(watermark.path)] if watermark else []),
                    *video_filter_args(watermark, scale=scale),
                    *_KEEP_METADATA_ARGS,
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "23",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-progress",
                    "pipe:1",
                    "-nostats",
                    str(out),
                ],
                timeout=_download_runtime_limits().transcode_timeout_seconds,
                job_id=job_id,
                message=transcode_message,
                duration_seconds=source_duration_seconds,
            )
        _check_cancellation(job_id)
    except BaseException:
        # A failed or interrupted encode leaves a truncated MP4 under the final name.
        with contextlib.suppress(OSError):
            out.unlink(missing_ok=True)
        raise
    finally:
        try:
            source_video.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Could not remove temp file %s: %s", source_video, exc)

    return out


def _get_filesize(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def _title_from_output_name(path: Path) -> str | None:
    stem = path.stem.removesuffix(SOURCE_MARKER)
    title = re.sub(r"\s\(\w+Quality\)$", "", stem).strip()
    return title or None


def _probe_media(
    path: Path,
    media_type: str,
    *,
    job_id: str | None = None,
) -> tuple[str | None, int | None, float | None]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,codec_name,bit_rate:format=bit_rate,duration",
        "-of",
        "json",
        str(path),
    ]
    try:
        output = _run_cmd(cmd, timeout=20, capture_stdout=True, job_id=job_id)
        data = json.loads(output or "{}")
    except JobCancelledError, ShutdownError:
        raise
    # ffprobe failure degrades to None after cancel and shutdown are re-raised.
    except Exception as exc:  # noqa: BLE001
        logger.warning("ffprobe failed for %s: %s", path, exc)
        return None, None, None

    streams = data.get("streams", [])
    target_kind = "audio" if media_type == "audio" else "video"
    selected_stream = next(
        (s for s in streams if s.get("codec_type") == target_kind),
        None,
    )

    codec = (selected_stream or {}).get("codec_name")

    bitrate_raw = (selected_stream or {}).get("bit_rate")
    if not bitrate_raw:
        bitrate_raw = (data.get("format") or {}).get("bit_rate")

    bitrate_kbps: int | None = None
    try:
        if bitrate_raw is not None:
            bitrate_kbps = max(1, int(int(bitrate_raw) / 1000))
    except TypeError, ValueError:
        bitrate_kbps = None

    duration_seconds: float | None = None
    try:
        duration_raw = (data.get("format") or {}).get("duration")
        if duration_raw is not None:
            # Rounded, not truncated: a 213.4 s track stored as 213 made the
            # trim guard reject a legitimate full-length selection.
            rounded = round_seconds(float(duration_raw))
            if rounded is not None:
                duration_seconds = max(1.0, rounded)
    except TypeError, ValueError:
        duration_seconds = None

    return codec, bitrate_kbps, duration_seconds


def process_job(job: Job) -> None:
    """Download, transcode, probe metadata, and optionally queue audio analysis."""
    job_id, url, type_, quality = job

    try:
        _check_job_alive(job_id)
        # Covers jobs queued, or replayed after a restart, before the platform was switched off.
        disabled_message = disabled_platform_message(url)
        if disabled_message:
            _transition_if_processing(job_id, "error", disabled_message)
            return
        # _download_media() owns the "downloading" transition for every path.
        out_path = _download_media(job_id, url, quality=quality, media_type=type_)

        filesize_bytes = _get_filesize(out_path)
        codec, bitrate_kbps, duration_seconds = _probe_media(out_path, type_, job_id=job_id)
        video_title = _title_from_output_name(out_path)
        # An empty probe must not erase the runtime the source reported at
        # submit time (see db.py::insert_job).
        measured: dict[str, Any] = {}
        if duration_seconds is not None:
            measured["duration_seconds"] = duration_seconds

        if type_ == "audio":
            _check_job_alive(job_id)
            transitioned = _transition_if_processing(
                job_id,
                "analysis",
                "Queued for audio analysis",
                filename=str(out_path),
                filesize_bytes=filesize_bytes,
                codec=codec,
                bitrate_kbps=bitrate_kbps,
                video_title=video_title,
                **measured,
            )
            if not transitioned:
                return

            if duration_seconds is None:
                # A failed probe keeps the runtime stored at submit time; the
                # analysis limit and the restart path both rely on that value.
                stored = get_job(job_id)
                duration_seconds = stored["duration_seconds"] if stored is not None else None
            analysis_result = submit_analysis(
                job_id,
                out_path,
                duration_seconds=duration_seconds,
            )
            if analysis_result is SubmitResult.QUEUE_FULL:
                logger.info("Audio analysis for %s deferred because the queue is full", job_id)
            elif analysis_result is SubmitResult.REJECTED_SHUTDOWN:
                logger.info("Audio analysis for %s remains pending during shutdown", job_id)
            return

        _check_job_alive(job_id)
        _transition_if_processing(
            job_id,
            "done",
            "Finished",
            filename=str(out_path),
            filesize_bytes=filesize_bytes,
            codec=codec,
            bitrate_kbps=bitrate_kbps,
            video_title=video_title,
            **measured,
        )

    except JobOwnershipLostError:
        # A worker-owned status write already failed once (see
        # _transition_worker_status_or_abort): the row moved to a state this
        # attempt does not own, so nothing further may be written here either -
        # doing so could resurrect a status another thread's retry already
        # replaced.
        logger.info("Job %s: worker attempt no longer owns this job, stopping", job_id)
    except JobCancelledError:
        # Guarded, not unconditional: the cancel marker was observed before the
        # download was torn down, and a retry issued in that window has already
        # reset the row to "queued" and re-enqueued it. Writing "cancelled" here
        # regardless would cancel that fresh attempt (an ABA race).
        logger.info("Job %s was cancelled", job_id)
        _transition_if_processing(job_id, "cancelled", "Job was cancelled by user")
    except ShutdownError:
        # Graceful shutdown - keep the job queued for the next startup.
        logger.info("Job %s interrupted by shutdown", job_id)
        update_job_if_status(job_id, WORKER_OWNED_STATUSES, status="queued")
        raise
    except Exception as exc:
        err_msg = _user_facing_error(url, exc)
        logger.exception("Job %s failed", job_id)
        _transition_if_processing(job_id, "error", err_msg)
    finally:
        with _cancel_lock:
            _cancelled_jobs.discard(job_id)


def worker() -> None:
    """Worker thread loop."""
    q = get_job_queue()
    while True:
        # Do not drain queued jobs during shutdown. They remain persisted as
        # ``queued`` and are replayed on the next application startup.
        if _shutdown_event.is_set():
            return

        try:
            job = q.get(timeout=0.5)
        except queue.Empty:
            continue

        job_id = job[0]
        # Keep the queue slot while a speedtest parks this job, preventing a duplicate refill.
        owns_job = False
        slot_released = False
        reserved_bandwidth = False
        try:
            if not bandwidth_gate.start_download(_shutdown_event):
                return
            reserved_bandwidth = True
            _release_queue_slot(job_id)
            slot_released = True
            if _shutdown_event.is_set():
                return

            with _cancel_lock:
                if job_id in _cancelled_jobs:
                    _transition_if_status(job_id, ("queued",), "cancelled", "Job was cancelled by user")
                    _cancelled_jobs.discard(job_id)
                    continue
                if not update_job_if_status(job_id, ("queued",), status="processing"):
                    logger.info("Skipping job %s because its state changed before worker pickup", job_id)
                    continue
                _mark_job_active(job_id)
                owns_job = True
            _emit(job_id, "processing", "Worker picked up job")
            process_job(job)
        except ShutdownError:
            logger.debug("Worker exiting due to shutdown, job %s is persisted as queued", job_id)
            return
        except Exception:
            logger.exception("Unhandled worker error for job %s", job_id)
            try:
                _transition_if_processing(job_id, "error", "Internal worker error")
            except Exception:
                logger.exception("Failed to persist internal error state for job %s", job_id)
        finally:
            if owns_job:
                with _cancel_lock:
                    _cancelled_jobs.discard(job_id)
                with _progress_lock:
                    _progress_snapshots.pop(job_id, None)
                _mark_job_inactive(job_id)
            if reserved_bandwidth:
                bandwidth_gate.finish_download()
            if not slot_released:
                _release_queue_slot(job_id)
            q.task_done()


def start_workers(n: int | None = None) -> None:
    """Start the background worker threads (count auto-detected via Governor)."""
    global _workers_started

    get_job_queue()
    if n is None:
        n = governor.worker_count

    with _worker_lock:
        if _workers_started:
            _worker_threads[:] = [thread for thread in _worker_threads if thread.is_alive()]
            if _worker_threads:
                return
            _workers_started = False

        _shutdown_event.clear()
        for _ in range(n):
            t = threading.Thread(target=worker, daemon=True)
            t.start()
            _worker_threads.append(t)

        logger.info(
            "Started %d worker threads (effective CPUs: %.2f)",
            n,
            governor.effective_cpus,
        )

        for platform, filename in PLATFORM_COOKIE_FILENAMES.items():
            resolved = _resolve_cookie_file(platform)
            if resolved.is_file():
                logger.info("Cookie file for %s: %s", platform, resolved)
            else:
                logger.info("No cookie file for %s (looked for %s)", platform, filename)

        _workers_started = True


def stop_workers(timeout: float = 5.0) -> None:
    """Signal workers to shut down and wait for them to finish."""
    global _workers_started

    _shutdown_event.set()
    with _worker_lock:
        threads = list(_worker_threads)

    # One shared deadline, not a per-thread slice: all threads watch the same
    # shutdown event, so total stop time stays O(timeout), not O(n * timeout).
    deadline = time.monotonic() + max(0.0, timeout)
    for t in threads:
        t.join(timeout=max(0.0, deadline - time.monotonic()))
        if t.is_alive():
            logger.warning("Worker thread %s did not stop cleanly", t.name)

    with _worker_lock:
        # Threads that outlived the join are still running and still watching
        # _shutdown_event. Dropping them here would hide them from
        # start_workers(), which would then clear that event and start a second
        # set alongside them - two workers on one job directory. Keeping them
        # makes the existing "already started" early return do its job.
        _worker_threads[:] = [thread for thread in _worker_threads if thread.is_alive()]
        _workers_started = bool(_worker_threads)
