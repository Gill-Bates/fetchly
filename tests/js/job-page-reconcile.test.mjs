//
// tests/js/job-page-reconcile.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

// The standalone job page reconciles with an HTTP snapshot whenever its stream
// opens. A snapshot requested before a live update must not be applied after it.
import assert from "node:assert/strict";
import test from "node:test";

const streams = [];

class FakeEventSource {
    static CLOSED = 2;

    constructor(url) {
        this.url = url;
        this.readyState = 1;
        streams.push(this);
    }

    close() {
        this.readyState = FakeEventSource.CLOSED;
    }
}

function fakeElement(dataset = {}) {
    const classes = new Set();
    return {
        dataset,
        textContent: "",
        className: "",
        style: {},
        classList: {
            toggle(name, force) {
                if (force) classes.add(name);
                else classes.delete(name);
            },
            add: (name) => classes.add(name),
            remove: (name) => classes.delete(name),
            contains: (name) => classes.has(name),
        },
        setAttribute() { },
    };
}

const elements = new Map();
for (const id of [
    "status", "message", "bpmValue", "bpmRow", "bpmConfidence", "downloadLink",
    "progressBar", "progressRow", "progressLabel", "etaText", "statusText",
]) {
    elements.set(id, fakeElement());
}
elements.set("jobStatusScript", fakeElement({ jobId: "job-9", initialStatus: "downloading" }));

globalThis.EventSource = FakeEventSource;
globalThis.document = {
    cookie: "",
    documentElement: { dataset: { lalalMaxDurationSeconds: "600", statusContract: "{\"downloadable\":[\"analysis\",\"analysis_done\",\"done\"],\"cancellable\":[\"downloading\",\"processing\",\"queued\",\"transcoding\"],\"retryable\":[\"cancelled\",\"error\"],\"terminal\":[\"analysis_done\",\"cancelled\",\"done\",\"error\"],\"progress\":[\"downloading\",\"transcoding\"],\"meta\":{\"analysis\":{\"label\":\"Analyzing\",\"color\":\"primary\"},\"analysis_done\":{\"label\":\"Done\",\"color\":\"success\"},\"cancelled\":{\"label\":\"Cancelled\",\"color\":\"secondary\"},\"done\":{\"label\":\"Done\",\"color\":\"success\"},\"downloading\":{\"label\":\"Downloading\",\"color\":\"primary\"},\"error\":{\"label\":\"Error\",\"color\":\"danger\"},\"processing\":{\"label\":\"Preparing\",\"color\":\"primary\"},\"queued\":{\"label\":\"Queued\",\"color\":\"primary\"},\"transcoding\":{\"label\":\"Transcoding\",\"color\":\"primary\"}}}" } },
    getElementById: (id) => elements.get(id) ?? null,
    querySelector: () => null,
};
const timers = [];
const cancelledTimers = new Set();
const windowHandlers = new Map();
globalThis.window = {
    addEventListener: (type, handler) => windowHandlers.set(type, handler),
    setTimeout: (callback) => timers.push(callback),
    clearTimeout: (id) => cancelledTimers.add(id),
    location: { replace() { } },
};

const snapshots = [];
globalThis.fetch = (url, options) => new Promise((resolve) => {
    snapshots.push({ url: String(url), options, resolve });
});

await import("../../app/static/js/job.js");

const settle = () => new Promise((resolve) => setImmediate(resolve));
const statusText = () => elements.get("statusText").textContent;

function answer(request, payload) {
    request.resolve({ ok: true, json: () => Promise.resolve(payload) });
}

test("a snapshot with no live update in between is applied", async () => {
    const stream = streams.at(-1);
    stream.onopen();
    assert.equal(snapshots.length, 1);
    assert.equal(snapshots[0].options.cache, "no-store");

    answer(snapshots[0], { id: "job-9", status: "processing" });
    await settle();

    assert.equal(statusText(), "Preparing");
});

test("a stream closed by an error response is reopened", async () => {
    const stream = streams.at(-1);
    stream.close();
    stream.onerror();
    assert.equal(snapshots.length, 2);

    answer(snapshots[1], { id: "job-9", status: "processing" });
    await settle();
    assert.equal(timers.length, 1);
    timers[0]();

    assert.equal(streams.length, 2);
});

test("a snapshot requested before a live terminal update does not revert it", async () => {
    const stream = streams.at(-1);
    stream.onopen();
    assert.equal(snapshots.length, 3);

    stream.onmessage({ data: JSON.stringify({ id: "job-9", status: "done" }) });
    assert.equal(statusText(), "Done");

    answer(snapshots[2], { id: "job-9", status: "processing" });
    await settle();

    assert.equal(statusText(), "Done");
    assert.equal(stream.readyState, FakeEventSource.CLOSED);
});

test("pagehide cancels a pending reconnect and persisted pageshow reconnects once", async () => {
    await import("../../app/static/js/job.js?pagehide-test");
    const stream = streams.at(-1);
    stream.close();
    const before = snapshots.length;
    stream.onerror();
    answer(snapshots[before], { id: "job-9", status: "processing" });
    await settle();
    const timerId = timers.length;
    const streamCount = streams.length;

    windowHandlers.get("pagehide")();
    assert.equal(cancelledTimers.has(timerId), true);
    timers.at(-1)();
    assert.equal(streams.length, streamCount, "even a delivered cancelled callback cannot reopen a hidden page");
    windowHandlers.get("pageshow")({ persisted: true });
    assert.equal(streams.length, streamCount + 1);
});

test("a terminal recovery snapshot is applied without scheduling a reconnect", async () => {
    await import("../../app/static/js/job.js?terminal-recovery-test");
    const stream = streams.at(-1);
    stream.close();
    const before = snapshots.length;
    const timerCount = timers.length;
    stream.onerror();
    stream.onerror();
    assert.equal(snapshots.length, before + 1, "only one recovery probe owns this closed stream");
    answer(snapshots[before], { id: "job-9", status: "done" });
    await settle();

    assert.equal(statusText(), "Done");
    assert.equal(timers.length, timerCount);
});

test("a recovery snapshot resolving after pagehide cannot render or reconnect", async () => {
    await import("../../app/static/js/job.js?late-recovery-test");
    const stream = streams.at(-1);
    stream.close();
    const before = snapshots.length;
    stream.onerror();
    const label = statusText();
    const timerCount = timers.length;
    windowHandlers.get("pagehide")();
    answer(snapshots[before], { id: "job-9", status: "processing" });
    await settle();

    assert.equal(statusText(), label);
    assert.equal(timers.length, timerCount);
});
