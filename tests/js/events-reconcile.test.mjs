//
// tests/js/events-reconcile.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

// events.js keeps the job store in sync with two sources: the SSE stream and
// HTTP snapshots. A snapshot must never overwrite a newer live update, a hidden
// tab must re-sync when it returns, and one frame's updates must merge cleanly.
import assert from "node:assert/strict";
import test from "node:test";

const documentHandlers = new Map();
const windowHandlers = new Map();
const streams = [];
const frames = [];
const fetchCalls = [];
let fetchHandler = null;

class FakeEventSource {
    static CLOSED = 2;

    constructor(url) {
        this.url = url;
        this.readyState = 1;
        this.onopen = null;
        this.onmessage = null;
        this.onerror = null;
        streams.push(this);
    }

    close() {
        this.readyState = FakeEventSource.CLOSED;
    }
}

globalThis.EventSource = FakeEventSource;
// No list surfaces exist here; jobs.js only needs the classes for instanceof checks.
globalThis.Element = class Element { };
globalThis.HTMLElement = class HTMLElement extends globalThis.Element { };
globalThis.HTMLTableRowElement = class HTMLTableRowElement extends globalThis.HTMLElement { };
globalThis.document = {
    cookie: "",
    readyState: "loading",
    visibilityState: "visible",
    documentElement: { dataset: { lalalMaxDurationSeconds: "600", statusContract: "{\"downloadable\":[\"analysis\",\"analysis_done\",\"done\"],\"cancellable\":[\"downloading\",\"processing\",\"queued\",\"transcoding\"],\"retryable\":[\"cancelled\",\"error\"],\"terminal\":[\"analysis_done\",\"cancelled\",\"done\",\"error\"],\"progress\":[\"downloading\",\"transcoding\"],\"meta\":{\"analysis\":{\"label\":\"Analyzing\",\"color\":\"primary\"},\"analysis_done\":{\"label\":\"Done\",\"color\":\"success\"},\"cancelled\":{\"label\":\"Cancelled\",\"color\":\"secondary\"},\"done\":{\"label\":\"Done\",\"color\":\"success\"},\"downloading\":{\"label\":\"Downloading\",\"color\":\"primary\"},\"error\":{\"label\":\"Error\",\"color\":\"danger\"},\"processing\":{\"label\":\"Preparing\",\"color\":\"primary\"},\"queued\":{\"label\":\"Queued\",\"color\":\"primary\"},\"transcoding\":{\"label\":\"Transcoding\",\"color\":\"primary\"}}}" } },
    addEventListener(type, handler) {
        documentHandlers.set(type, handler);
    },
    dispatchEvent() { },
    querySelector() {
        return null;
    },
    getElementById() {
        return null;
    },
};
globalThis.window = {
    matchMedia: () => ({ matches: false, addEventListener() { } }),
    addEventListener(type, handler) {
        windowHandlers.set(type, handler);
    },
    removeEventListener() { },
    dispatchEvent() { },
    requestAnimationFrame(callback) {
        frames.push(callback);
        return frames.length;
    },
    cancelAnimationFrame() {
        frames.length = 0;
    },
    setTimeout: (...args) => setTimeout(...args),
    location: { replace() { } },
};
globalThis.fetch = (url, options) => {
    fetchCalls.push({ url: String(url), options });
    return fetchHandler(String(url));
};

const { connectEventStream, getLiveUpdateEpoch, hasLiveUpdateSince } = await import("../../app/static/js/events.js");
const { getJobById, loadMore, prependJob, upsertJobSnapshot } = await import("../../app/static/js/jobs.js");

const respond = (body) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
const settle = () => new Promise((resolve) => setImmediate(resolve));

function flushFrames() {
    const pending = frames.splice(0);
    pending.forEach((callback) => callback());
}

function send(stream, payload) {
    stream.onmessage({ data: JSON.stringify(payload) });
    flushFrames();
}

function setVisibility(state) {
    document.visibilityState = state;
    documentHandlers.get("visibilitychange")();
}

/** Hide and show the tab, then open the replacement stream. */
function hideAndReturn() {
    setVisibility("hidden");
    setVisibility("visible");
    const stream = streams.at(-1);
    stream.onopen();
    return stream;
}

const jobsRequests = () => fetchCalls.filter((call) => call.url.startsWith("/api/jobs?"));

test("returning to a hidden tab reconciles exactly once on the next open", async () => {
    fetchHandler = () => respond([{ id: "vis-1", status: "done" }]);
    upsertJobSnapshot({ id: "vis-1", status: "downloading", progress: 40 });

    const first = connectEventStream();
    first.onopen();
    await settle();
    assert.equal(jobsRequests().length, 0, "first open needs no snapshot");

    setVisibility("hidden");
    assert.equal(first.readyState, FakeEventSource.CLOSED);
    setVisibility("visible");
    streams.at(-1).onopen();
    await settle();

    assert.equal(jobsRequests().length, 1);
    assert.equal(getJobById("vis-1").status, "done");
    assert.equal(jobsRequests()[0].options.cache, "no-store");

    streams.at(-1).onopen();
    await settle();
    assert.equal(jobsRequests().length, 1, "a plain later open does not reconcile again");
});

test("a snapshot that arrives after a newer live update does not overwrite it", async () => {
    upsertJobSnapshot({ id: "race-1", status: "downloading", progress: 50 });
    const before = jobsRequests().length;

    let release;
    let calls = 0;
    fetchHandler = () => {
        calls += 1;
        if (calls === 1) {
            return new Promise((resolve) => {
                release = () => resolve({
                    ok: true,
                    json: () => Promise.resolve([{ id: "race-1", status: "processing" }]),
                });
            });
        }
        return respond([{ id: "race-1", status: "done" }]);
    };

    const stream = hideAndReturn();
    await settle();
    send(stream, { id: "race-1", status: "done", seq: 5 });
    assert.equal(getJobById("race-1").status, "done");

    release();
    await settle();
    await settle();

    assert.equal(getJobById("race-1").status, "done");
    assert.equal(jobsRequests().length - before, 2, "skipped entry triggers one re-run");
});

test("reconcile retries are bounded when a job keeps changing", async () => {
    upsertJobSnapshot({ id: "chatty-1", status: "downloading", progress: 1 });
    const before = jobsRequests().length;
    let seq = 100;

    fetchHandler = () => {
        seq += 1;
        send(streams.at(-1), { id: "chatty-1", status: "downloading", progress: seq - 100, seq });
        return respond([{ id: "chatty-1", status: "downloading", progress: 0 }]);
    };

    hideAndReturn();
    await settle();
    await settle();

    assert.equal(jobsRequests().length - before, 3);
    assert.notEqual(getJobById("chatty-1").progress, 0);
});

test("a status without progress drops the progress of an update coalesced in the same frame", () => {
    upsertJobSnapshot({ id: "merge-1", status: "queued" });
    const stream = streams.at(-1);

    stream.onmessage({ data: JSON.stringify({ id: "merge-1", status: "downloading", progress: 70 }) });
    stream.onmessage({ data: JSON.stringify({ id: "merge-1", status: "processing" }) });
    flushFrames();

    const job = getJobById("merge-1");
    assert.equal(job.status, "processing");
    assert.equal(job.progress ?? null, null);
});

test("a progress-bearing status keeps the coalesced progress", () => {
    upsertJobSnapshot({ id: "merge-2", status: "queued" });
    const stream = streams.at(-1);

    stream.onmessage({ data: JSON.stringify({ id: "merge-2", status: "downloading", progress: 70 }) });
    stream.onmessage({ data: JSON.stringify({ id: "merge-2", message: "still going" }) });
    flushFrames();

    assert.equal(getJobById("merge-2").progress, 70);
});

test("a snapshot of an unknown job older than a live update is refetched, not stored", async () => {
    const stream = streams.at(-1);
    const releases = [];
    let calls = 0;
    fetchHandler = (url) => {
        assert.equal(url.startsWith("/api/jobs/rec-1"), true);
        calls += 1;
        if (calls === 1) {
            return new Promise((resolve) => {
                releases.push(() => resolve({
                    ok: true,
                    json: () => Promise.resolve({ id: "rec-1", status: "downloading" }),
                }));
            });
        }
        return respond({ id: "rec-1", status: "done" });
    };

    send(stream, { id: "rec-1", status: "downloading", seq: 1 });
    send(stream, { id: "rec-1", status: "done", seq: 2 });
    releases[0]();
    await settle();
    await settle();

    assert.equal(calls, 2, "the stale snapshot triggers one refetch");
    assert.equal(getJobById("rec-1").status, "done");
    assert.equal(fetchCalls.at(-1).options.cache, "no-store");
});

test("pagination preserves prepends during a pending page and counts duplicate server rows", async () => {
    const offsets = [];
    let release;
    const pending = loadMore((offset) => {
        offsets.push(offset);
        return new Promise((resolve) => { release = resolve; });
    });
    prependJob({ id: "paging-new", status: "queued", created_at: "9999-01-01" });
    const page = Array.from({ length: 50 }, (_, index) => ({ id: `paging-${index}`, status: "done" }));
    page[0] = { id: "paging-new", status: "queued" };
    release(page);
    await pending;
    await loadMore((offset) => { offsets.push(offset); return Promise.resolve([]); });

    assert.equal(offsets[1], offsets[0] + 51);
    assert.equal(getJobById("paging-49").status, "done");
});

test("a failed stream probe cannot reconnect over a replacement stream", async () => {
    let release;
    fetchHandler = () => new Promise((resolve) => { release = resolve; });
    const failed = streams.at(-1);
    failed.onerror();
    assert.equal(fetchCalls.at(-1).options.cache, "no-store");
    const replacement = connectEventStream();
    release({ ok: true, json: () => Promise.resolve([]) });
    await settle();

    assert.equal(connectEventStream(), replacement);
    assert.equal(replacement.readyState, 1);
});

test("hasLiveUpdateSince flags a response requested before a live update", () => {
    upsertJobSnapshot({ id: "epoch-1", status: "queued" });
    const epoch = getLiveUpdateEpoch();
    assert.equal(hasLiveUpdateSince("epoch-1", epoch), false);

    send(streams.at(-1), { id: "epoch-1", status: "processing", seq: 1 });
    assert.equal(hasLiveUpdateSince("epoch-1", epoch), true);
    assert.equal(hasLiveUpdateSince("epoch-1", getLiveUpdateEpoch()), false);
});

test("a protection mark still holds after more than 1000 other jobs updated", () => {
    const stream = streams.at(-1);
    const epoch = getLiveUpdateEpoch();
    stream.onmessage({ data: JSON.stringify({ id: "evict-first", status: "done" }) });
    for (let index = 0; index < 1000; index += 1) {
        stream.onmessage({ data: JSON.stringify({ id: `evict-${index}`, status: "queued" }) });
    }

    assert.equal(hasLiveUpdateSince("evict-first", epoch), true);
    assert.equal(hasLiveUpdateSince("evict-first", getLiveUpdateEpoch()), false);
});

test("a replayed sequence of a recent job is still rejected once the sequence map overflows", () => {
    const stream = streams.at(-1);
    for (let index = 0; index < 1001; index += 1) {
        stream.onmessage({ data: JSON.stringify({ id: `seq-${index}`, status: "queued", seq: 5 }) });
    }
    const epoch = getLiveUpdateEpoch();
    stream.onmessage({ data: JSON.stringify({ id: "seq-1000", status: "queued", seq: 5 }) });

    assert.equal(getLiveUpdateEpoch(), epoch);
});

test("an update older than every evicted mark is dropped while a newer one is accepted", () => {
    fetchHandler = () => respond([]);
    // A reopened stream clears the sequence state, so each test starts from seq 1.
    const stream = hideAndReturn();
    stream.onmessage({ data: JSON.stringify({ id: "idle-job", status: "queued", seq: 1 }) });
    for (let index = 0; index < 1000; index += 1) {
        stream.onmessage({ data: JSON.stringify({ id: `busy-${index}`, status: "queued", seq: index + 2 }) });
    }

    const epoch = getLiveUpdateEpoch();
    stream.onmessage({ data: JSON.stringify({ id: "idle-job", status: "done", seq: 1 }) });
    assert.equal(getLiveUpdateEpoch(), epoch, "replay behind the evicted floor must be dropped");

    stream.onmessage({ data: JSON.stringify({ id: "idle-job", status: "done", seq: 5000 }) });
    assert.equal(getLiveUpdateEpoch(), epoch + 1, "a newer update of the idle job must be accepted");
});

test("a reopened stream resets the sequence floor so a restarted server is not ignored", () => {
    fetchHandler = () => respond([]);
    const stream = hideAndReturn();
    const epoch = getLiveUpdateEpoch();
    stream.onmessage({ data: JSON.stringify({ id: "after-restart", status: "queued", seq: 1 }) });

    assert.equal(getLiveUpdateEpoch(), epoch + 1);
});
