<!-- Parent: ../AGENTS.md -->

# app/runtime/ — Process Runtime

**Purpose:** Resource governance and server logging that shape how the single process runs.

## Key Files

| File | Purpose |
| --- | --- |
| `speedtest.py` | Bandwidth measurement at start and daily (`gillbates-speedtest`), supervised by the watchdog; `SPEEDTEST_ENABLED` disables it, the `speedtest_enabled` setting stops scheduled runs; the latest result is stored as `speedtest_last_result` |
| `bandwidth.py` | Shared in-process `BandwidthGate` for download workers and speedtests: active download reservations postpone scheduled measurements and refuse manual runs; a measurement parks workers before job processing until it releases the gate or shutdown stops the wait |
| `governor.py` | Resource governor: cgroup/cpuset CPU detection, memory thresholds (cgroup v1/v2 headroom excludes reclaimable `inactive_file`, `total_inactive_file` on v1, clamped; a missing `memory.stat` keeps the old behaviour), semaphores, backpressure |
| `gunicorn_logging.py` | Gunicorn logger class `FetchlyGunicornLogger`, plus the `LOG` line format (`LineLog`), which `run.py` reuses for the Uvicorn log lines; referenced by string in `docker/entrypoint.sh` (`--logger-class app.runtime.gunicorn_logging.FetchlyGunicornLogger`) and checked by `tests/test_gunicorn_logging.py` |

## For AI Agents
- Moving `gunicorn_logging.py` requires changing the entrypoint flag and the test together
- `speedtest.py` owns a manual run's package lease across task creation and shutdown. On task-creation failure, close the unsubmitted coroutine and release the lease; on shutdown, cancel/await the task and release the retained lease in `finally`, even if the task never started. Do not rely only on `_execute()`'s `async with lease` for cleanup.
- `tests/test_speedtest.py` owns immediate cancellation, running cancellation and task-creation failure regressions; retain them when changing manual task/lease ownership.
- Speedtest failures and cancellation must publish an error rather than an idle state that looks successful; scheduled read failures use the retry interval. The frontend announces completion only for a new measurement result.
- A failed memory-refresh thread start must reset `_memory_refreshing`, allowing the next stale-cache read to retry. Never leave backpressure bound to a permanently stale cache after resource exhaustion.
- Tests: `tests/test_governor_semaphores.py`, `tests/test_memory_backpressure.py`, `tests/test_runtime_settings.py`, `tests/test_speedtest.py`

**Last Updated:** 2026-12-25
