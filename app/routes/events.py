#!/usr/bin/env python3
#
# app/routes/events.py
# Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
# SPDX-License-Identifier: MPL-2.0
#

"""Server-sent event routes for real-time updates."""

import asyncio
import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from contextlib import suppress
from itertools import count
from typing import Any
from weakref import finalize

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..auth.rate_limit import rate_limit
from ..runtime import speedtest
from .auth import current_user, require_user

logger = logging.getLogger(__name__)

router = APIRouter(tags=["events"])

_shutdown_event: asyncio.Event | None = None
_SSE_KEEPALIVE_SECONDS = 5.0
_SSE_QUEUE_MAXSIZE = 32
_MAX_SSE_CONNECTIONS = 200
# In-memory and process-local: clients only see events from the same process.
# A multi-process deployment would need a shared broker (e.g. Redis).
_sse_connections: set[asyncio.Queue[dict[str, Any]]] = set()
_job_sse_connections: defaultdict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)
_speedtest_sse_connections: set[asyncio.Queue[dict[str, Any]]] = set()
_sse_sequence = count(1)
# Slots handed out to SSE responses that are built but not necessarily started
# yet. Counted on the event-loop thread only, so check-and-increment is atomic.
_reserved_connections = 0


class _ConnectionSlot:
    """One reserved SSE connection slot; ``release()`` is idempotent."""

    __slots__ = ("_released",)

    def __init__(self) -> None:
        global _reserved_connections
        _reserved_connections += 1
        self._released = False

    def release(self) -> None:
        global _reserved_connections
        if self._released:
            return
        self._released = True
        _reserved_connections -= 1


def _reserve_connection_slot() -> _ConnectionSlot:
    """Reserve a slot synchronously or raise 503 when the cap is reached."""
    if _reserved_connections >= _MAX_SSE_CONNECTIONS:
        raise HTTPException(status_code=503, detail="Too many event streams")
    return _ConnectionSlot()


class SSEStreamingResponse(StreamingResponse):
    """StreamingResponse variant that treats graceful-shutdown cancellation as normal.

    It also owns the reserved connection slot: the slot is freed when the ASGI
    call ends, even if the body generator never started.
    """

    slot: _ConnectionSlot | None = None

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            if self.slot is not None:
                self.slot.release()

    async def listen_for_disconnect(self, receive):
        with suppress(asyncio.CancelledError):
            await super().listen_for_disconnect(receive)


def publish_payload(payload: dict[str, Any]) -> None:
    """Broadcast a payload to all current SSE subscribers.

    Must be called on the event-loop thread: the subscriber queues are plain
    ``asyncio.Queue`` objects and are not thread-safe. Worker threads hand their
    events over through ``loop.call_soon_threadsafe()`` in ``app/main.py``, which
    is why the broadcaster - not the worker - calls this.
    """
    sequenced_payload = dict(payload)
    sequenced_payload.setdefault("seq", next(_sse_sequence))
    _publish_sse_payload(sequenced_payload)


def publish_speedtest(payload: dict[str, Any]) -> None:
    """Send the speedtest state to its subscribers; event-loop thread only."""
    for subscriber in set(_speedtest_sse_connections):
        _enqueue_sse_payload(subscriber, payload)


speedtest.set_publisher(publish_speedtest)


def broadcast_shutdown() -> None:
    """Signal all SSE clients to close their connections gracefully."""
    shutdown_payload = {"type": "shutdown"}
    for subscriber in _sse_connections | _speedtest_sse_connections:
        _enqueue_sse_payload(subscriber, shutdown_payload)
    for subscribers in _job_sse_connections.values():
        for subscriber in set(subscribers):
            _enqueue_sse_payload(subscriber, shutdown_payload)


def _enqueue_sse_payload(subscriber: asyncio.Queue[dict[str, Any]], payload: dict[str, Any]) -> None:
    """Deliver an event and request a REST resync when the queue overflows."""
    try:
        subscriber.put_nowait(payload)
        return
    except asyncio.QueueFull:
        pass

    with suppress(asyncio.QueueEmpty):
        subscriber.get_nowait()

    if payload.get("type") == "shutdown":
        replacement = payload
    else:
        replacement = {
            "type": "resync_required",
            "seq": payload.get("seq"),
            "job_id": payload.get("id") or payload.get("job_id"),
        }
    try:
        subscriber.put_nowait(replacement)
    except asyncio.QueueFull:
        logger.debug("Dropping SSE resync marker because subscriber queue stayed full")


def _prune_empty_job_subscribers(job_id: str) -> None:
    subscribers = _job_sse_connections.get(job_id)
    if subscribers is not None and not subscribers:
        _job_sse_connections.pop(job_id, None)


def _publish_sse_payload(payload: dict[str, Any]) -> None:
    subscribers = set(_sse_connections)
    job_id = str(payload.get("id") or payload.get("job_id") or "").strip()
    if job_id:
        subscribers.update(_job_sse_connections.get(job_id, ()))

    for subscriber in subscribers:
        _enqueue_sse_payload(subscriber, payload)


def _subscribe_sse(queue_set: set[asyncio.Queue[dict[str, Any]]]) -> asyncio.Queue[dict[str, Any]]:
    subscriber: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=_SSE_QUEUE_MAXSIZE)
    queue_set.add(subscriber)
    return subscriber


def _unsubscribe_sse(
    queue_set: set[asyncio.Queue[dict[str, Any]]],
    subscriber: asyncio.Queue[dict[str, Any]],
) -> None:
    queue_set.discard(subscriber)


def _format_sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, separators=(',', ':'))}\n\n"


async def _sse_stream(request: Request, subscriber: asyncio.Queue[dict[str, Any]]):
    yield "retry: 2000\n\n"
    try:
        while True:
            if current_user(request) is None:
                yield _format_sse({"type": "authentication_required"})
                return
            if _shutdown_event is not None and _shutdown_event.is_set():
                yield _format_sse({"type": "shutdown"})
                return
            if await request.is_disconnected():
                return

            # Race queue.get() against shutdown event
            get_task = asyncio.create_task(subscriber.get())
            wait_tasks: list[asyncio.Task[Any]] = [get_task]
            if _shutdown_event is not None:
                shutdown_task = asyncio.create_task(_shutdown_event.wait())
                wait_tasks.append(shutdown_task)
            else:
                shutdown_task = None

            try:
                done, _ = await asyncio.wait(
                    wait_tasks,
                    timeout=_SSE_KEEPALIVE_SECONDS,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            except asyncio.CancelledError:
                get_task.cancel()
                if shutdown_task:
                    shutdown_task.cancel()
                raise

            # Stop the queue read before yielding to shutdown cleanup at the timeout boundary.
            if not get_task.done():
                get_task.cancel()
                with suppress(asyncio.CancelledError):
                    await get_task

            if shutdown_task and not shutdown_task.done():
                shutdown_task.cancel()
                with suppress(asyncio.CancelledError):
                    await shutdown_task

            if not done and get_task.cancelled():
                # Timed out: send a keepalive.
                get_task.cancel()
                with suppress(asyncio.CancelledError):
                    await get_task
                if current_user(request) is None:
                    yield _format_sse({"type": "authentication_required"})
                    return
                yield ": keepalive\n\n"
                continue

            if shutdown_task in done:
                get_task.cancel()
                with suppress(asyncio.CancelledError):
                    await get_task
                yield _format_sse({"type": "shutdown"})
                return

            if get_task.done() and not get_task.cancelled():
                payload = get_task.result()
                if current_user(request) is None:
                    yield _format_sse({"type": "authentication_required"})
                    return
                yield _format_sse(payload)
    except asyncio.CancelledError:
        logger.debug("SSE stream cancelled during shutdown")
        return


def _build_sse_response(
    request: Request,
    subscribe: Callable[[], asyncio.Queue[dict[str, Any]]],
    cleanup: Callable[[asyncio.Queue[dict[str, Any]]], None],
    slot: _ConnectionSlot | None = None,
) -> StreamingResponse:
    async def _stream_with_cleanup():
        # Subscribe inside the generator so registration and cleanup are
        # paired by construction: if Starlette never drives this generator
        # (e.g. the client disconnects before the first iteration), the
        # subscriber is never registered either, and nothing leaks.
        subscriber: asyncio.Queue[dict[str, Any]] | None = None
        try:
            subscriber = subscribe()
            async for chunk in _sse_stream(request, subscriber):
                yield chunk
        except asyncio.CancelledError:
            return
        finally:
            if subscriber is not None:
                cleanup(subscriber)
            if slot is not None:
                slot.release()

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    response = SSEStreamingResponse(_stream_with_cleanup(), media_type="text/event-stream", headers=headers)
    if slot is not None:
        response.slot = slot
        # Backstop for a response that is dropped without ever being called.
        finalize(response, slot.release)
    return response


@router.get("/events", dependencies=[Depends(rate_limit("30/minute"))])
async def sse_events(request: Request, _user: str = Depends(require_user)):
    """Server-sent event stream for dashboard job updates."""
    slot = _reserve_connection_slot()
    try:
        return _build_sse_response(
            request,
            lambda: _subscribe_sse(_sse_connections),
            lambda subscriber: _unsubscribe_sse(_sse_connections, subscriber),
            slot,
        )
    except BaseException:
        slot.release()
        raise


@router.get("/api/jobs/{job_id}/events", dependencies=[Depends(rate_limit("30/minute"))])
async def sse_job_events(job_id: uuid.UUID, request: Request, _user: str = Depends(require_user)):
    """Server-sent event stream for a single job detail page."""
    slot = _reserve_connection_slot()
    job_id_str = str(job_id)

    def _subscribe() -> asyncio.Queue[dict[str, Any]]:
        # Touch the defaultdict only once the stream really starts, so an
        # abandoned request never leaves an empty set behind.
        return _subscribe_sse(_job_sse_connections[job_id_str])

    def _cleanup(subscriber: asyncio.Queue[dict[str, Any]]) -> None:
        subscribers = _job_sse_connections.get(job_id_str)
        if subscribers is not None:
            _unsubscribe_sse(subscribers, subscriber)
        _prune_empty_job_subscribers(job_id_str)

    try:
        return _build_sse_response(request, _subscribe, _cleanup, slot)
    except BaseException:
        slot.release()
        raise


@router.get("/api/speedtest/events", dependencies=[Depends(rate_limit("30/minute"))])
async def sse_speedtest_events(request: Request, _user: str = Depends(require_user)):
    """Server-sent speedtest state: the current one first, then every change."""
    slot = _reserve_connection_slot()

    def _subscribe() -> asyncio.Queue[dict[str, Any]]:
        subscriber = _subscribe_sse(_speedtest_sse_connections)
        subscriber.put_nowait(speedtest.snapshot())
        return subscriber

    try:
        return _build_sse_response(
            request,
            _subscribe,
            lambda subscriber: _unsubscribe_sse(_speedtest_sse_connections, subscriber),
            slot,
        )
    except BaseException:
        slot.release()
        raise


def init_sse_shutdown_event() -> None:
    """Initialize the SSE shutdown event. Call once at startup."""
    global _shutdown_event
    _shutdown_event = asyncio.Event()


def signal_sse_shutdown() -> None:
    """Signal all SSE streams to exit gracefully."""
    if _shutdown_event is not None:
        _shutdown_event.set()
    broadcast_shutdown()
