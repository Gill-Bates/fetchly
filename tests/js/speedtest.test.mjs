//
// tests/js/speedtest.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import test from "node:test";

// api.js pulls in config.js, which refuses to load without the page bootstrap data.
const statusContract = { downloadable: [], cancellable: [], retryable: [], terminal: [], progress: [], meta: {} };
globalThis.document = {
    documentElement: {
        dataset: { lalalMaxDurationSeconds: "600", statusContract: JSON.stringify(statusContract) },
    },
};

const { bindSpeedtest, describeProgress, formatServerNetwork } = await import("../../app/static/js/speedtest.js");

test("progress shows the live rate only while measuring a direction", () => {
    assert.deepEqual(describeProgress(null), { phase: "Initializing…", percent: "0%", rate: "" });
    assert.deepEqual(describeProgress({ phase: "download", progress: 0.42, mbps: 93.456 }, "en-US"), {
        phase: "Measuring download…",
        percent: "42%",
        rate: "93.46 Mbit/s",
    });
    assert.equal(describeProgress({ phase: "server_select", progress: 0.1, message: "Selecting…", mbps: 5 }).rate, "");
});

test("the server network line omits unknown parts", () => {
    assert.equal(formatServerNetwork({}), "");
    assert.equal(formatServerNetwork({ server_city: "Berlin", server_asn: 64500, server_as_org: "Example" }), "Berlin · AS64500 Example");
});

function bindOpenPanel(t, { statsStatus = 200 } = {}) {
    const streams = [];
    const timers = [];
    const redirects = [];
    class FakeEventSource {
        static CLOSED = 2;
        constructor() {
            this.readyState = 1;
            streams.push(this);
        }
        close() { this.readyState = FakeEventSource.CLOSED; }
    }
    const button = { disabled: false, addEventListener() { } };
    const elements = {
        settingsSystemPanel: { classList: { contains: () => true } },
        settingsSystemTab: { addEventListener() { } },
    };
    const windowListeners = {};
    const stubs = {
        EventSource: FakeEventSource,
        fetch: async () => new Response("{}", { status: statsStatus, headers: { "content-type": "application/json" } }),
        window: {
            addEventListener: (type, listener) => { windowListeners[type] = listener; },
            clearTimeout() { },
            setTimeout: (callback) => timers.push(callback),
            location: { replace: (url) => redirects.push(url) },
        },
    };
    const saved = Object.fromEntries(Object.keys(stubs).map((key) => [key, globalThis[key]]));
    Object.assign(globalThis, stubs);
    document.querySelector = () => ({ querySelector: () => button });
    document.getElementById = (id) => elements[id];
    t.after(() => Object.assign(globalThis, saved));

    bindSpeedtest();
    const settle = async () => {
        for (let i = 0; i < 5; i += 1) await new Promise((resolve) => setImmediate(resolve));
    };
    return { streams, timers, redirects, windowListeners, settle };
}

const send = (stream, type) => stream.onmessage({ data: JSON.stringify({ type }) });

test("a server shutdown reconnects the speedtest stream", (t) => {
    const { streams, timers, redirects } = bindOpenPanel(t);
    send(streams[0], "shutdown");
    assert.equal(streams[0].readyState, globalThis.EventSource.CLOSED);
    timers.at(-1)();
    assert.equal(streams.length, 2);
    assert.deepEqual(redirects, []);
});

test("an expired session leads to the login page instead of a reconnect", async (t) => {
    const announced = bindOpenPanel(t);
    send(announced.streams[0], "authentication_required");
    assert.deepEqual(announced.redirects, ["/login"]);
    assert.equal(announced.timers.length, 0);

    const refused = bindOpenPanel(t, { statsStatus: 401 });
    refused.streams[0].readyState = globalThis.EventSource.CLOSED;
    refused.streams[0].onerror();
    await refused.settle();
    assert.deepEqual(refused.redirects, ["/login"]);
    assert.equal(refused.streams.length, 1);
});

test("a page restored from the back/forward cache reopens the stream", (t) => {
    const { streams, windowListeners } = bindOpenPanel(t);
    windowListeners.pagehide();
    windowListeners.pageshow({ persisted: true });
    assert.equal(streams.length, 2);
});
