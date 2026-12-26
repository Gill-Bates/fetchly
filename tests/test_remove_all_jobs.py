#!/usr/bin/env python3
#
# tests/test_remove_all_jobs.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

import asyncio
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from app.routes import api
from app.utils import db


class RemoveAllJobsTests(unittest.TestCase):
    def test_removes_job_rows_artifacts_and_share_links(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            db_path = data_dir / "jobs.db"
            job_ids = [str(uuid.uuid4()), str(uuid.uuid4())]

            jobs_root = data_dir / "jobs"
            with (
                patch.object(db, "DB_PATH", db_path),
                patch.object(api, "jobs_dir", return_value=jobs_root),
            ):
                db.init_db()
                for job_id in job_ids:
                    db.insert_job(job_id, "https://example.com/video", "video", "max", "queued")
                    job_directory = jobs_root / job_id
                    job_directory.mkdir(parents=True)
                    (job_directory / "download.mp4").write_bytes(b"video")

                with db.get_db() as connection:
                    connection.execute(
                        "INSERT INTO share_links (token, job_id, max_uses) VALUES (?, ?, ?)",
                        ("share-link-one", job_ids[0], 0),
                    )
                    connection.execute(
                        "INSERT INTO share_links (token, job_id, max_uses) VALUES (?, ?, ?)",
                        ("share-link-two", job_ids[1], 1),
                    )
                    connection.commit()

                result = asyncio.run(api.api_remove_all_jobs("test-user"))

                self.assertEqual(result["jobs_deleted"], 2)
                self.assertEqual(result["files_deleted"], 2)
                self.assertEqual(result["share_links_deleted"], 2)
                self.assertEqual(db.list_job_ids(), [])
                self.assertTrue(all(not (jobs_root / job_id).exists() for job_id in job_ids))
                with db.get_db() as connection:
                    self.assertEqual(
                        connection.execute("SELECT COUNT(*) FROM share_links").fetchone()[0],
                        0,
                    )

    def test_one_failed_directory_cleanup_keeps_only_that_job_registered(self) -> None:
        from fastapi import HTTPException

        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            jobs_root = data_dir / "jobs"
            job_ids = [str(uuid.uuid4()) for _ in range(3)]
            with (
                patch.object(db, "DB_PATH", data_dir / "jobs.db"),
                patch.object(api, "jobs_dir", return_value=jobs_root),
            ):
                db.init_db()
                jobs_root.mkdir()
                for job_id in job_ids:
                    db.insert_job(job_id, "https://example.com/video", "video", "max", "queued")
                with db.get_db() as connection:
                    for index, job_id in enumerate(job_ids):
                        connection.execute(
                            "INSERT INTO share_links (token, job_id, max_uses) VALUES (?, ?, ?)",
                            (f"share-link-{index}", job_id, 0),
                        )
                    connection.commit()
                (jobs_root / job_ids[0]).mkdir()
                (jobs_root / job_ids[2]).mkdir()
                # A plain file where the directory belongs makes this cleanup fail.
                (jobs_root / job_ids[1]).write_bytes(b"not a directory")

                with self.assertRaises(HTTPException) as raised:
                    asyncio.run(api.api_remove_all_jobs("test-user"))

                self.assertEqual(raised.exception.status_code, 500)
                self.assertEqual(db.list_job_ids(), [job_ids[1]])
                with db.get_db() as connection:
                    tokens = [row[0] for row in connection.execute("SELECT token FROM share_links")]
                self.assertEqual(tokens, ["share-link-1"])
                self.assertEqual(sorted(p.name for p in jobs_root.iterdir()), [job_ids[1]])

    def test_cancellation_runs_off_the_event_loop(self) -> None:
        """worker.cancel_job() waits out a SIGTERM grace period per running job,
        so the bulk loop must not execute on the event-loop thread.
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            db_path = data_dir / "jobs.db"
            job_ids = [str(uuid.uuid4()), str(uuid.uuid4())]
            cancel_threads: list[int] = []

            def record_cancel(job_id: str) -> None:
                cancel_threads.append(threading.get_ident())

            jobs_root = data_dir / "jobs"
            with (
                patch.object(db, "DB_PATH", db_path),
                patch.object(api, "jobs_dir", return_value=jobs_root),
                patch.object(api, "cancel_worker_job", record_cancel),
            ):
                db.init_db()
                for job_id in job_ids:
                    db.insert_job(job_id, "https://example.com/video", "video", "max", "queued")
                    (jobs_root / job_id).mkdir(parents=True)

                async def run() -> None:
                    loop_thread = threading.get_ident()
                    await api.api_remove_all_jobs("test-user")
                    self.assertEqual(len(cancel_threads), len(job_ids))
                    self.assertTrue(all(ident != loop_thread for ident in cancel_threads))

                asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
