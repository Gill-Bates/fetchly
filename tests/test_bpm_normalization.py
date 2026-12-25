#!/usr/bin/env python3
#
# tests/test_bpm_normalization.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import math
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.audio import beat_this, bpm
from app.audio.beat_this import BeatThisResult
from app.audio.bpm import BPMResult
from app.audio.normalization import normalize_bpm


class NormalizeBpmTests(unittest.TestCase):
    def test_rejects_non_positive_and_non_finite_values(self) -> None:
        for value in (0.0, -1.0, math.inf, -math.inf, math.nan):
            with self.subTest(value=value):
                self.assertEqual(normalize_bpm(value), 0.0)

    def test_preserves_values_inside_supported_range(self) -> None:
        for value in (70.0, 120.0, 180.0):
            with self.subTest(value=value):
                self.assertEqual(normalize_bpm(value), value)

    def test_normalizes_binary_tempo_multiples(self) -> None:
        cases = {
            35.0: 70.0,
            45.0: 90.0,
            181.0: 90.5,
            360.0: 180.0,
            720.0: 180.0,
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(normalize_bpm(value), expected)

    def test_tiny_positive_input_does_not_overflow(self) -> None:
        for value in (5e-324, 1e-310):
            with self.subTest(value=value):
                self.assertTrue(70.0 <= normalize_bpm(value) <= 180.0)


class EssentiaResultTests(unittest.TestCase):
    def _extract(self, raw_bpm: float, raw_confidence: float) -> BPMResult:
        standard = MagicMock()
        with (
            patch.dict(sys.modules, {"essentia": MagicMock(), "essentia.standard": standard}),
            patch.object(bpm, "_get_rhythm_extractor") as extractor,
        ):
            extractor.return_value.return_value = (raw_bpm, [], raw_confidence, [], [])
            return bpm._extract_bpm_essentia(Path("audio.wav"))

    def test_confidence_is_scaled_to_the_unit_range(self) -> None:
        for raw, expected in ((0.0, 0.0), (2.66, 0.5), (5.32, 1.0), (6.0, 1.0)):
            with self.subTest(raw=raw):
                self.assertAlmostEqual(self._extract(120.0, raw).confidence, expected)

    def test_raw_tempo_is_bounded_before_folding(self) -> None:
        for raw, expected in ((35.0, 70.0), (360.0, 180.0), (34.0, 0.0), (1000.0, 0.0)):
            with self.subTest(raw=raw):
                self.assertEqual(self._extract(raw, 2.0).bpm, expected)

    def test_implausible_raw_tempo_clears_confidence_too(self) -> None:
        for raw in (0.0, -1.0, 34.0, 1000.0, math.nan, math.inf):
            with self.subTest(raw=raw):
                self.assertEqual(self._extract(raw, 2.66), BPMResult(0.0, 0.0))

    def test_direct_extraction_preserves_subthreshold_confidence(self) -> None:
        confidence = bpm._MIN_CONFIDENCE / 2
        with (
            patch.object(bpm, "_ensure_file_exists"),
            patch.object(bpm, "_run_ffmpeg"),
            patch.object(bpm, "_extract_bpm_essentia", return_value=BPMResult(120.0, confidence)),
        ):
            self.assertEqual(bpm.extract_bpm(Path("audio.wav")), BPMResult(0.0, confidence))


class BpmCascadeValidationTests(unittest.TestCase):
    def test_unusable_essentia_tempo_clears_confidence_without_beat_this(self) -> None:
        for tempo in (0.0, -1.0):
            with self.subTest(tempo=tempo):
                with (
                    patch.object(bpm, "_ensure_file_exists"),
                    patch.object(bpm, "extract_bpm", return_value=BPMResult(tempo, 0.5)),
                    patch.object(beat_this, "is_beat_this_available", return_value=False),
                ):
                    self.assertEqual(bpm.extract_bpm_cascade(Path("audio.wav")), BPMResult(0.0, 0.0))

    def test_octave_normalized_results_use_the_existing_disagreement_policy(self) -> None:
        for essentia_raw, beat_this_raw in ((179.0, 181.0), (69.5, 70.5), (90.0, 180.0)):
            with self.subTest(essentia_raw=essentia_raw, beat_this_raw=beat_this_raw):
                essentia_tempo = normalize_bpm(essentia_raw)
                beat_this_tempo = normalize_bpm(beat_this_raw)
                with (
                    patch.object(bpm, "_ensure_file_exists"),
                    patch.object(bpm, "extract_bpm", return_value=BPMResult(essentia_tempo, 0.8)),
                    patch.object(bpm, "_run_ffmpeg"),
                    patch.object(beat_this, "is_beat_this_available", return_value=True),
                    patch.object(
                        beat_this,
                        "extract_bpm_beat_this",
                        return_value=BeatThisResult(beat_this_tempo, 0.6, 16),
                    ),
                ):
                    result = bpm.extract_bpm_cascade(Path("audio.wav"))
                self.assertEqual(result.bpm, essentia_tempo)
                self.assertAlmostEqual(result.confidence, 0.7)

    def test_agreement_never_lowers_the_stronger_confidence(self) -> None:
        with (
            patch.object(bpm, "_ensure_file_exists"),
            patch.object(bpm, "extract_bpm", return_value=BPMResult(120.0, 0.2)),
            patch.object(bpm, "_run_ffmpeg"),
            patch.object(beat_this, "is_beat_this_available", return_value=True),
            patch.object(beat_this, "extract_bpm_beat_this", return_value=BeatThisResult(121.0, 0.95, 16)),
        ):
            result = bpm.extract_bpm_cascade(Path("audio.wav"))

        self.assertEqual(result.confidence, 0.95)

    def test_non_finite_essentia_confidence_cannot_boost_the_fused_result(self) -> None:
        for confidence in (math.nan, math.inf):
            with self.subTest(confidence=confidence):
                with (
                    patch.object(bpm, "_ensure_file_exists"),
                    patch.object(bpm, "_run_ffmpeg"),
                    patch.object(bpm, "_extract_bpm_essentia", return_value=BPMResult(120.0, confidence)),
                ):
                    direct_result = bpm.extract_bpm(Path("audio.wav"))
                self.assertEqual(direct_result, BPMResult(0.0, 0.0))

                with (
                    patch.object(bpm, "_ensure_file_exists"),
                    patch.object(bpm, "extract_bpm", return_value=BPMResult(120.0, confidence)),
                    patch.object(bpm, "_run_ffmpeg"),
                    patch.object(beat_this, "is_beat_this_available", return_value=True),
                    patch.object(
                        beat_this,
                        "extract_bpm_beat_this",
                        return_value=BeatThisResult(121.0, 0.9, 16),
                    ),
                ):
                    result = bpm.extract_bpm_cascade(Path("audio.wav"))

                self.assertEqual(result.bpm, 121.0)
                self.assertEqual(result.confidence, 0.9)

    def test_beat_this_zero_confidence_is_not_an_accepted_tempo(self) -> None:
        with (
            patch.object(bpm, "_ensure_file_exists"),
            patch.object(bpm, "extract_bpm", return_value=BPMResult(0.0, 0.0)),
            patch.object(bpm, "_run_ffmpeg"),
            patch.object(beat_this, "is_beat_this_available", return_value=True),
            patch.object(
                beat_this,
                "extract_bpm_beat_this",
                return_value=BeatThisResult(120.0, 0.0, 16),
            ),
        ):
            result = bpm.extract_bpm_cascade(Path("audio.wav"))

        self.assertEqual(result, BPMResult(0.0, 0.0))


class FfmpegDecodeTests(unittest.TestCase):
    def test_failure_and_timeout_keep_only_the_stderr_tail_and_close_it(self) -> None:
        stderr = None
        for error in (subprocess.CalledProcessError(2, "ffmpeg"), subprocess.TimeoutExpired("ffmpeg", 120)):
            with self.subTest(error=type(error)):

                def fail_with_stderr(_cmd, _error=error, **kwargs):
                    nonlocal stderr
                    stderr = kwargs["stderr"]
                    stderr.write(b"discarded-prefix" + b"x" * 600 + b" final diagnostic")
                    stderr.flush()
                    raise _error

                with patch.object(bpm.subprocess, "run", side_effect=fail_with_stderr):
                    with self.assertRaisesRegex(RuntimeError, "final diagnostic$") as caught:
                        bpm._run_ffmpeg(Path("audio.wav"), Path("output.wav"))

                self.assertNotIn("discarded-prefix", str(caught.exception))
                self.assertIs(caught.exception.__cause__, error)
                assert stderr is not None
                self.assertTrue(stderr.closed)


if __name__ == "__main__":
    unittest.main()
