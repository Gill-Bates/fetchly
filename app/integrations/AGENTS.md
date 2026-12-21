<!-- Parent: ../AGENTS.md -->

# app/integrations/ — External Service Policy

**Purpose:** Policy for third-party services. Currently only Lalal.ai, in `lalal/`; its API client is the `gillbates-lalal-ai` package.

## Key Files

| File | Purpose |
| --- | --- |
| `lalal/policy.py` | Policy guards: duration guard, quota and size caps, stem download names (uses `audio.naming`); `lalalaai_duration_guard` (600 s, `LALAL_MAX_DURATION_SECONDS`) applies to trimmed and non-trim splits, and an unknown duration is rejected; `max_result_download_bytes()` reads the result size cap and is passed to `LalalClient(max_download_bytes=...)` |

## For AI Agents
- `routes/lalal.py` imports `LalalClient` from `gillbates_lalal_ai` lazily inside handlers; keep it that way so tests can patch `gillbates_lalal_ai.LalalClient`
- Tests: `tests/test_lalal_minutes.py`, `tests/test_lalal_policy.py`, `tests/test_lalal_route_safety.py`; client tests live in `python-libraries/packages/lalal/tests`
