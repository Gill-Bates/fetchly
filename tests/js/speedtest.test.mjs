//
// tests/js/speedtest.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import test from "node:test";
import { FakeElement } from "./helpers/fake-dom.mjs";

// api.js pulls in config.js, which refuses to load without the page bootstrap data.
const statusContract = { downloadable: [], cancellable: [], retryable: [], terminal: [], progress: [], meta: {} };
globalThis.document = {
    documentElement: {
        dataset: { lalalMaxDurationSeconds: "600", statusContract: JSON.stringify(statusContract) },
    },
};

const { bindSpeedtest, describeProgress, formatServerNetwork, renderSpeedtest } = await import("../../app/static/js/speedtest.js");

test("progress shows the live rate only while measuring a direction", () => {
    assert.deepEqual(describeProgress(null), { phase: "Initializing…", percent: "0%", rate: "" });
    assert.deepEqual(describeProgress({ phase: "download", progress: 0.42, mbps: 93.456 }, "en-US"), {
        phase: "Measuring download…",
        percent: "42%",
        rate: "93.46 Mbit/s",
    });
    assert.equal(describeProgress({ phase: "server_select", progress: 0.1, message: "Selecting…", mbps: 5 }).rate, "");
});

test("results show whole speeds and latency without jitter", () => {
    const nodes = new Map();
    const card = { querySelector: (selector) => {
        if (!nodes.has(selector)) nodes.set(selector, new FakeElement("div"));
        return nodes.get(selector);
    } };
    renderSpeedtest(card, { running: false, result: {
        download_mbit: 5974.27, upload_mbit: 4013.98, rtt_ms: 6.89, jitter_ms: 0.04,
    } });
    const formatter = new Intl.NumberFormat();
    assert.equal(nodes.get("[data-speedtest-download]").textContent, `${formatter.format(5974)} Mbit/s`);
    assert.equal(nodes.get("[data-speedtest-upload]").textContent, `${formatter.format(4014)} Mbit/s`);
    assert.equal(nodes.get("[data-speedtest-rtt]").textContent, "7 ms");
});

test("the server network line omits unknown parts", () => {
    assert.equal(formatServerNetwork({}), "");
    assert.equal(formatServerNetwork({ server_city: "Berlin", server_asn: 64500, server_as_org: "Example" }), "Berlin · AS64500 Example");
});

test("unknown progress never renders NaN percent", () => {
    for (const progress of [undefined, null, "bad", NaN, Infinity]) {
        assert.equal(describeProgress({ phase: "ping", progress }).percent, "0%");
    }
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
    const button = new FakeElement("button");
    const nodes = new Map();
    const body = new FakeElement("body");
    const card = { querySelector: (selector) => {
        if (selector === "[data-speedtest-run]") return button;
        if (!nodes.has(selector)) nodes.set(selector, new FakeElement("div"));
        return nodes.get(selector);
    } };
    const elements = {
        settingsSystemPanel: { classList: { contains: () => true } },
        settingsSystemTab: { addEventListener() { } },
    };
    const windowListeners = {};
    const stubs = {
        requestAnimationFrame: (callback) => callback(),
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
    const savedDocument = { querySelector: document.querySelector, getElementById: document.getElementById, body: document.body, createElement: document.createElement };
    document.body = body;
    document.createElement = (tag) => new FakeElement(tag);
    document.querySelector = () => card;
    document.getElementById = (id) => elements[id];
    t.after(() => Object.assign(globalThis, saved));
    t.after(() => Object.assign(document, savedDocument));

    bindSpeedtest();
    const settle = async () => {
        for (let i = 0; i < 5; i += 1) await new Promise((resolve) => setImmediate(resolve));
    };
    return { streams, timers, redirects, windowListeners, settle, body, button, nodes };
}

const send = (stream, type) => stream.onmessage({ data: JSON.stringify({ type }) });

test("malformed speedtest payloads are ignored without an exception", (t) => {
    const { streams } = bindOpenPanel(t);
    for (const data of ["invalid", "null", "1"]) {
        assert.doesNotThrow(() => streams[0].onmessage({ data }));
    }
});

test("an interrupted measurement cannot announce success for an old result", (t) => {
    const { streams, body } = bindOpenPanel(t);
    const deliver = (state) => streams[0].onmessage({ data: JSON.stringify({ type: "speedtest", progress: null, ...state }) });
    const result = { measured_at: "2026-12-25T10:00:00Z" };
    deliver({ running: true, result });
    deliver({ running: false, result, error: "Measurement failed unexpectedly" });
    deliver({ running: true, result });
    deliver({ running: false, result, error: null });
    assert.equal(body.children.length, 0);
    deliver({ running: true, result });
    deliver({ running: false, result: { measured_at: "2026-12-25T11:00:00Z" }, error: null });
    assert.ok(body.textContent.includes("Speed test completed"));
});

test("a timed-out start request re-enables the button and shows the error", async (t) => {
    const { button, body } = bindOpenPanel(t);
    globalThis.fetch = async (_url, options) => {
        assert.ok(options.signal);
        throw new DOMException("Request timed out", "TimeoutError");
    };
    const listeners = button._listeners.get("click");
    await listeners[0].handler();
    assert.equal(button.disabled, false);
    assert.ok(body.textContent.includes("Request timed out"));
});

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


test("reopening the page restores a running measurement without starting another", (t) => {
    const { streams, windowListeners, nodes } = bindOpenPanel(t);
    let requests = 0;
    globalThis.fetch = () => { requests += 1; throw new Error("unexpected request"); };
    const state = { type: "speedtest", running: true, progress: { phase: "download", progress: 0.5, mbps: 123.456 }, result: null };
    streams[0].onmessage({ data: JSON.stringify(state) });
    windowListeners.pagehide();
    windowListeners.pageshow({ persisted: true });
    streams[1].onmessage({ data: JSON.stringify(state) });
    assert.equal(nodes.get("[data-speedtest-phase]").textContent, "Measuring download…");
    assert.equal(nodes.get("[data-speedtest-percent]").textContent, "50%");
    assert.equal(requests, 0);
});
