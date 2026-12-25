#!/usr/bin/env python3
#
# app/audio/bpm.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""BPM detection with Essentia and beat_this, fused by confidence.

Callers are responsible for concurrency control.
"""

import logging
import math
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Final, NamedTuple

from .normalization import is_plausible_raw_bpm, normalize_bpm

logger = logging.getLogger(__name__)

# Analyze only the first 2 minutes of long files.
_MAX_ANALYSIS_DURATION: Final[int] = 120
_FFMPEG_ERROR_TAIL_BYTES: Final[int] = 500
_FFMPEG_TIMEOUT_SECONDS: Final[int] = 120
# Documented upper bound of the multifeature confidence; beat_this already reports 0..1.
_ESSENTIA_MAX_CONFIDENCE: Final[float] = 5.32
# 0.2 on Essentia's own scale, expressed on the common 0..1 scale.
_MIN_CONFIDENCE: Final[float] = 0.2 / _ESSENTIA_MAX_CONFIDENCE

_essentia_local = threading.local()


class BPMResult(NamedTuple):
    """Result of BPM detection."""

    bpm: float
    confidence: float


def _validated_detector_result(result: BPMResult) -> BPMResult:
    if not math.isfinite(result.bpm) or not math.isfinite(result.confidence):
        return BPMResult(bpm=0.0, confidence=0.0)
    if result.bpm <= 0 or result.confidence <= 0:
        return BPMResult(bpm=0.0, confidence=0.0)
    return result


def _ensure_file_exists(file_path: Path) -> None:
    if not file_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {file_path}")


def _get_rhythm_extractor():
    """Return a thread-local Essentia rhythm extractor instance."""
    extractor = getattr(_essentia_local, "rhythm_extractor", None)
    if extractor is None:
        from essentia.standard import RhythmExtractor2013

        extractor = RhythmExtractor2013(method="multifeature")
        _essentia_local.rhythm_extractor = extractor
    return extractor


def _run_ffmpeg(
    input_path: Path,
    output_path: Path,
    *,
    filters: str | None = None,
    duration: int | None = None,
) -> None:
    """Decode to mono 44.1 kHz with optional ``-af`` filters and ``-t`` cap.

    Raises RuntimeError on non-zero exit or timeout.
    """
    cmd = ["ffmpeg", "-y", "-i", str(input_path), "-ac", "1", "-ar", "44100", "-vn"]

    if duration is not None:
        cmd.extend(["-t", str(duration)])

    if filters:
        cmd.extend(["-af", filters])

    cmd.append(str(output_path))

    with tempfile.TemporaryFile() as stderr_file:

        def _stderr_tail() -> str:
            stderr_file.seek(0, 2)
            size = stderr_file.tell()
            stderr_file.seek(max(0, size - _FFMPEG_ERROR_TAIL_BYTES))
            return stderr_file.read().decode(errors="replace").strip()

        try:
            subprocess.run(
                cmd,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=stderr_file,
                timeout=_FFMPEG_TIMEOUT_SECONDS,
            )
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(
                f"ffmpeg failed for {input_path.name} (exit {exc.returncode}): {_stderr_tail() or 'no stderr output'}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"ffmpeg timed out for {input_path.name}: {_stderr_tail() or 'no stderr output'}"
            ) from exc


def _extract_bpm_essentia(audio_path: Path) -> BPMResult:
    """Extract BPM from a mono WAV using Essentia's RhythmExtractor2013.

    The confidence is scaled from Essentia's 0..5.32 to 0..1.
    """
    from essentia.standard import MonoLoader  # heavy; imported lazily

    loader = MonoLoader(filename=str(audio_path))
    audio = loader()

    bpm, _, confidence, _, _ = _get_rhythm_extractor()(audio)

    raw_bpm = float(bpm)
    if not is_plausible_raw_bpm(raw_bpm):
        return BPMResult(bpm=0.0, confidence=0.0)
    bpm = normalize_bpm(raw_bpm)
    confidence = float(confidence) / _ESSENTIA_MAX_CONFIDENCE
    # Non-finite values pass through so result validation can reject them.
    if math.isfinite(confidence):
        confidence = min(1.0, max(0.0, confidence))

    return BPMResult(bpm=bpm, confidence=confidence)


def extract_bpm(
    file_path: Path,
    *,
    max_duration: int = _MAX_ANALYSIS_DURATION,
) -> BPMResult:
    """Extract BPM from an audio file in a single analysis pass.

    Decodes to mono 44.1 kHz WAV (highpass only), runs RhythmExtractor2013,
    normalizes into the 70-180 range, and forces ``bpm=0.0`` when the raw
    tempo is implausible or the confidence is below ``_MIN_CONFIDENCE``.

    Subthreshold confidence is retained for diagnostics even when BPM is zero.
    Raises FileNotFoundError if the file is missing and RuntimeError on an
    ffmpeg failure or timeout. Other detector exceptions propagate unchanged.
    """
    _ensure_file_exists(file_path)

    with tempfile.TemporaryDirectory(prefix="bpm_") as tmp:
        tmp_dir = Path(tmp)
        clean_wav = tmp_dir / "clean.wav"

        # highpass=f=40 removes sub-bass rumble that confuses beat detection.
        # No loudnorm: it distorts transients and hurts detection.
        logger.debug("Decoding and preprocessing %s for BPM analysis", file_path.name)
        _run_ffmpeg(
            file_path,
            clean_wav,
            duration=max_duration,
            filters="highpass=f=40",
        )

        logger.debug("Running Essentia BPM detection")
        result = _validated_detector_result(_extract_bpm_essentia(clean_wav))

        if result.confidence < _MIN_CONFIDENCE:
            logger.debug(
                "Ignoring low-confidence BPM result for %s (confidence=%.2f)",
                file_path.name,
                result.confidence,
            )
            result = BPMResult(bpm=0.0, confidence=result.confidence)

    logger.debug(
        "BPM detection complete: %.1f BPM (confidence: %.2f)",
        result.bpm,
        result.confidence,
    )

    return result


def extract_bpm_cascade(
    file_path: Path,
    *,
    max_duration: int = _MAX_ANALYSIS_DURATION,
) -> BPMResult:
    """Extract BPM by cascading Essentia and beat_this.

    Runs Essentia RhythmExtractor2013, then beat_this. Within 5 BPM, results
    are confidence-weighted averaged and confidence is boosted, never below the
    stronger detector's; otherwise the higher-confidence result wins with a
    0.1 confidence penalty (floored at zero). Detector results are already
    normalized; half/double-time results within that range are not aligned.

    Missing detector dependencies and RuntimeError, OSError or ValueError fall
    back to the other detector, or zero BPM and confidence if neither succeeds.
    A missing input file and MemoryError propagate unchanged.
    """
    _ensure_file_exists(file_path)

    logger.debug("Cascade step 1: Running Essentia BPM detection for %s", file_path.name)
    try:
        essentia_result = extract_bpm(file_path, max_duration=max_duration)
    except MemoryError:
        raise
    except (ImportError, RuntimeError, OSError, ValueError) as exc:
        logger.warning("Essentia BPM detection failed: %s", exc)
        essentia_result = BPMResult(bpm=0.0, confidence=0.0)
    essentia_result = _validated_detector_result(essentia_result)

    logger.debug("Cascade step 2: Running beat_this for %s", file_path.name)
    try:
        from .beat_this import extract_bpm_beat_this, is_beat_this_available

        if not is_beat_this_available():
            logger.debug("beat_this not available, using Essentia result only")
            return essentia_result

        with tempfile.TemporaryDirectory(prefix="beat_this_") as tmp:
            bounded_audio = Path(tmp) / "input.wav"
            # No highpass here, unlike the Essentia pass: beat_this is a trained model with
            # its own front end and expects the untouched spectrum, while the
            # rumble filter exists for Essentia's onset detection. Both results
            # end up comparable because each detector normalizes its tempo into
            # the same range (see normalization.normalize_bpm).
            _run_ffmpeg(file_path, bounded_audio, duration=max_duration)
            beat_this_result = extract_bpm_beat_this(bounded_audio)
            beat_this_result = _validated_detector_result(
                BPMResult(beat_this_result.bpm, beat_this_result.confidence),
            )
    except MemoryError:
        raise
    except ImportError:
        logger.debug("beat_this import failed, using Essentia result only")
        return essentia_result
    except (RuntimeError, OSError, ValueError) as exc:
        logger.warning("beat_this failed: %s, using Essentia result only", exc)
        return essentia_result

    # Combine the two detector results.
    essentia_bpm = essentia_result.bpm
    essentia_conf = essentia_result.confidence
    beat_this_bpm = beat_this_result.bpm
    beat_this_conf = beat_this_result.confidence

    if essentia_bpm <= 0 and beat_this_bpm <= 0:
        logger.debug("Both algorithms failed for %s", file_path.name)
        return BPMResult(bpm=0.0, confidence=0.0)

    if essentia_bpm <= 0:
        logger.debug("Essentia failed, using beat_this result: %.1f BPM", beat_this_bpm)
        return beat_this_result

    if beat_this_bpm <= 0:
        logger.debug("beat_this failed, using Essentia result: %.1f BPM", essentia_bpm)
        return essentia_result

    bpm_diff = abs(essentia_bpm - beat_this_bpm)

    if bpm_diff <= 5.0:
        # Both confidences are positive here: validation zeroes the BPM otherwise.
        total_conf = essentia_conf + beat_this_conf
        combined_bpm = (essentia_bpm * essentia_conf + beat_this_bpm * beat_this_conf) / total_conf
        combined_conf = min(1.0, max(total_conf / 2.0 + 0.1, essentia_conf, beat_this_conf))

        logger.debug(
            "Cascade: Algorithms agree (diff=%.1f). "
            "Essentia=%.1f (%.2f), beat_this=%.1f (%.2f) -> Combined=%.1f (%.2f)",
            bpm_diff,
            essentia_bpm,
            essentia_conf,
            beat_this_bpm,
            beat_this_conf,
            combined_bpm,
            combined_conf,
        )
        return BPMResult(bpm=combined_bpm, confidence=combined_conf)

    # Algorithms disagree: use the one with higher confidence
    if essentia_conf >= beat_this_conf:
        logger.debug(
            "Cascade: Algorithms disagree (diff=%.1f). Preferring Essentia=%.1f (%.2f) over beat_this=%.1f (%.2f)",
            bpm_diff,
            essentia_bpm,
            essentia_conf,
            beat_this_bpm,
            beat_this_conf,
        )
        return BPMResult(bpm=essentia_bpm, confidence=max(0.0, essentia_conf - 0.1))

    logger.debug(
        "Cascade: Algorithms disagree (diff=%.1f). Preferring beat_this=%.1f (%.2f) over Essentia=%.1f (%.2f)",
        bpm_diff,
        beat_this_bpm,
        beat_this_conf,
        essentia_bpm,
        essentia_conf,
    )
    return BPMResult(bpm=beat_this_bpm, confidence=max(0.0, beat_this_conf - 0.1))
