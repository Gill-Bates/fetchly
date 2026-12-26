<!-- Parent: ../AGENTS.md -->

# app/integrations/ — External Service Policy

**Purpose:** Policy for third-party services. Currently only Lalal.ai, in `lalal/`; its API client is the `gillbates-lalal-ai` package.

## Key Files

| File | Purpose |
| --- | --- |
| `lalal/policy.py` | Shared duration constants (`LALAL_MAX_DURATION_SECONDS`, 600 s), cached-balance conversion, stem download names (uses `audio.naming`) and result-size helper; `routes/lalal.py` enforces `lalalaai_duration_guard` for non-trim splits, rejecting unknown or over-limit durations when enabled; `routes/trim.py` always caps trim selections at 600 s; `max_result_download_bytes()` reads the result size cap and is passed to `LalalClient(max_download_bytes=...)` |

## For AI Agents
- `routes/lalal.py` imports `LalalClient` from `gillbates_lalal_ai` lazily inside handlers; keep it that way so tests can patch `gillbates_lalal_ai.LalalClient`
- Tests: `tests/test_lalal_minutes.py`, `tests/test_lalal_policy.py`, `tests/test_lalal_route_safety.py`; client tests live in `python-libraries/packages/lalal/tests`
