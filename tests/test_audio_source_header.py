#!/usr/bin/env python3
#
# tests/test_audio_source_header.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""``X-Audio-Quality`` on /audio-source reports provenance, not codec quality."""

import asyncio
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.routes import media
from app.utils import db
from app.utils.fs import job_dir
from tests._support import WebAppTestCase


class AudioSourceProvenanceHeaderTests(WebAppTestCase):
    def setUp(self) -> None:
        super().setUp()

        from app.main import BASE_DIR, templates

        # Point DATA_DIR at the per-test tempdir so get_data_dir(), job_dir()
        # and resolve_job_path() (all global, env-based now) agree on one root.
        self.data_dir = Path(self._tmp.name)
        env_patcher = patch.dict("os.environ", {"DATA_DIR": str(self.data_dir)})
        env_patcher.start()
        self.addCleanup(env_patcher.stop)

        context_patcher = patch.object(
            media,
            "_MEDIA_CONTEXT",
            media.MediaContext(base_dir=BASE_DIR, templates=templates),
        )
        context_patcher.start()
        self.addCleanup(context_patcher.stop)

    def _audio_job(self, filename: str) -> str:
        job_id = str(uuid.uuid4())
        # The route resolves the stored path against get_data_dir(); build the
        # file under the same global per-job dir so the two match.
        job_directory = job_dir(job_id)
        job_directory.mkdir(parents=True, exist_ok=True)
        file_path = job_directory / filename
        file_path.write_bytes(b"not really audio")
        db.insert_job(job_id, "https://example.com/track", "audio", "max", "queued")
        db.update_job(job_id, status="done", filename=str(file_path))
        return job_id

    def test_a_kept_as_is_source_is_labelled_by_provenance(self) -> None:
        # ".m4a" is a browser-safe container, so no MP3 fallback is involved -
        # and it is lossy, which is exactly why the header must not say
        # "lossless" just because the file was stored unchanged.
        job_id = self._audio_job("track.source.m4a")
        response = self.client.get(f"/audio-source/{job_id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Audio-Quality"], "source")

    def test_a_converted_file_is_labelled_converted(self) -> None:
        job_id = self._audio_job("track.mp3")
        response = self.client.get(f"/audio-source/{job_id}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Audio-Quality"], "converted")


class Mp3PublicationTests(unittest.TestCase):
    def test_empty_transcode_never_replaces_existing_output_or_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "track.source.opus", Path(tmp) / "track.mp3"
            source.write_bytes(b"source")
            target.write_bytes(b"original")

            async def ffmpeg(cmd):
                Path(cmd[-1]).write_bytes(b"")
                return 0, b""

            with (
                patch.object(media, "_mp3_cache_is_valid", return_value=False),
                patch.object(media, "_run_mp3_ffmpeg", ffmpeg),
                patch.object(media, "governor", SimpleNamespace(transcode_semaphore=asyncio.Semaphore(1))),
                self.assertRaisesRegex(RuntimeError, "empty"),
            ):
                asyncio.run(media.transcode_to_mp3(source, target))
            self.assertEqual(source.read_bytes(), b"source")
            self.assertEqual(target.read_bytes(), b"original")
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), sorted([source.name, target.name]))

    def test_empty_recent_mp3_cache_is_invalid_without_deleting_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            source, cache = Path(tmp) / "track.source.opus", Path(tmp) / "track.mp3"
            source.write_bytes(b"source")
            cache.touch()
            self.assertFalse(asyncio.run(media._mp3_cache_is_valid(cache, source)))
            self.assertTrue(cache.exists())


if __name__ == "__main__":
    unittest.main()
