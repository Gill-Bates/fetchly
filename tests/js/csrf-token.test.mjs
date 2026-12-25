//
// tests/js/csrf-token.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import test from "node:test";

const nodes = new Map();
globalThis.document = {
    cookie: "",
    documentElement: {
        dataset: {
            csrfCookieName: "configured_csrf",
            // api.js pulls in config.js, which refuses to load without these.
            lalalMaxDurationSeconds: "600",
            statusContract: "{\"downloadable\":[\"analysis\",\"analysis_done\",\"done\"],\"cancellable\":[\"downloading\",\"processing\",\"queued\",\"transcoding\"],\"retryable\":[\"cancelled\",\"error\"],\"terminal\":[\"analysis_done\",\"cancelled\",\"done\",\"error\"],\"progress\":[\"downloading\",\"transcoding\"],\"meta\":{\"analysis\":{\"label\":\"Analyzing\",\"color\":\"primary\"},\"analysis_done\":{\"label\":\"Done\",\"color\":\"success\"},\"cancelled\":{\"label\":\"Cancelled\",\"color\":\"secondary\"},\"done\":{\"label\":\"Done\",\"color\":\"success\"},\"downloading\":{\"label\":\"Downloading\",\"color\":\"primary\"},\"error\":{\"label\":\"Error\",\"color\":\"danger\"},\"processing\":{\"label\":\"Preparing\",\"color\":\"primary\"},\"queued\":{\"label\":\"Queued\",\"color\":\"primary\"},\"transcoding\":{\"label\":\"Transcoding\",\"color\":\"primary\"}}}",
        },
    },
    querySelector(selector) {
        return nodes.get(selector) ?? null;
    },
};

const { combineAbortSignals, createTimeoutSignal, getCsrfToken } = await import("../../app/static/js/utils.js");
const { fetchJobs, submitJob } = await import("../../app/static/js/api.js");

test("an already-aborted read opens no shared network request", async (t) => {
    const realFetch = globalThis.fetch;
    let calls = 0;
    globalThis.fetch = async () => { calls += 1; return new Response("[]"); };
    t.after(() => { globalThis.fetch = realFetch; });
    const controller = new AbortController();
    controller.abort();
    await assert.rejects(fetchJobs(0, { signal: controller.signal }), { name: "AbortError" });
    assert.equal(calls, 0);
});

test("fallback timeout keeps TimeoutError through combined signals", (t) => {
    const descriptor = Object.getOwnPropertyDescriptor(AbortSignal, "timeout");
    const anyDescriptor = Object.getOwnPropertyDescriptor(AbortSignal, "any");
    const realSetTimeout = globalThis.setTimeout;
    const realClearTimeout = globalThis.clearTimeout;
    let expire;
    Object.defineProperty(AbortSignal, "timeout", { value: undefined, configurable: true });
    Object.defineProperty(AbortSignal, "any", { value: undefined, configurable: true });
    globalThis.setTimeout = (callback) => { expire = callback; return 1; };
    globalThis.clearTimeout = () => { };
    t.after(() => {
        Object.defineProperty(AbortSignal, "timeout", descriptor);
        Object.defineProperty(AbortSignal, "any", anyDescriptor);
        globalThis.setTimeout = realSetTimeout;
        globalThis.clearTimeout = realClearTimeout;
    });
    const timeout = createTimeoutSignal(10);
    const controller = new AbortController();
    const combined = combineAbortSignals([controller.signal, timeout.signal]);
    expire();
    assert.equal(timeout.signal.reason.name, "TimeoutError");
    assert.equal(combined.signal.reason.name, "TimeoutError");
    combined.cleanup();
    timeout.cleanup();
});

test("login submits the rotated cookie token rather than the old form token", async (t) => {
    const listeners = new Map();
    const element = (value = "") => ({
        value, textContent: "", disabled: false,
        attributes: new Map(),
        classList: { add() { }, remove() { } },
        addEventListener(type, callback) { this[type] = callback; },
        setAttribute(name, value) { this.attributes.set(name, value); },
        removeAttribute(name) { this.attributes.delete(name); }, focus() { },
    });
    const form = element();
    const elements = new Map([
        ["login-form", form], ["submit-btn", element()], ["username", element("admin")], ["password", element("secret")],
    ]);
    const oldDocument = { readyState: document.readyState, getElementById: document.getElementById };
    const realFetch = globalThis.fetch;
    const realWindow = globalThis.window;
    const realError = console.error;
    document.readyState = "complete";
    document.getElementById = (id) => elements.get(id) || null;
    document.cookie = "configured_csrf=rotated-token";
    nodes.set('input[name="csrf_token"]', { value: "old-token" });
    globalThis.window = { addEventListener: (type, callback) => listeners.set(type, callback), setTimeout: () => 1, clearTimeout() { } };
    const calls = [];
    globalThis.fetch = async (url, options) => {
        calls.push({ url, options });
        return new Response("{}", { status: 401, headers: { "content-type": "application/json" } });
    };
    console.error = () => { };
    t.after(() => {
        Object.assign(document, oldDocument);
        globalThis.fetch = realFetch;
        globalThis.window = realWindow;
        console.error = realError;
    });
    await import("../../app/static/js/login.js");
    await form.submit({ preventDefault() { } });
    assert.equal(calls[0].url, "/login");
    assert.equal(calls[0].options.headers["X-CSRF-Token"], "rotated-token");
    const password = elements.get("password");
    assert.equal(password.value, "", "credential rejection clears the submitted password");
    for (const outcome of [429, 403, 500, "network", "timeout"]) {
        password.value = "retry-password";
        globalThis.fetch = async () => {
            if (outcome === "network") throw new TypeError("Failed to fetch");
            if (outcome === "timeout") throw new DOMException("Timed out", "AbortError");
            return new Response("{}", { status: outcome, headers: { "content-type": "application/json" } });
        };
        await form.submit({ preventDefault() { } });
        assert.equal(password.value, "retry-password", String(outcome));
        assert.equal(password.disabled, false);
        assert.equal(elements.get("submit-btn").disabled, false);
        assert.equal(password.attributes.has("aria-invalid"), false);
    }
    globalThis.fetch = async () => new Response('{"ok":false}', { headers: { "content-type": "application/json" } });
    await form.submit({ preventDefault() { } });
    assert.equal(password.value, "");
    password.value = "success-password";
    const redirects = [];
    window.location = { origin: "https://fetchly.test", assign: (url) => redirects.push(url) };
    globalThis.fetch = async () => new Response('{"ok":true,"redirect":"/"}', { headers: { "content-type": "application/json" } });
    await form.submit({ preventDefault() { } });
    assert.equal(password.value, "");
    assert.deepEqual(redirects, ["/"]);
    password.value = "leaving-password";
    listeners.get("pagehide")();
    assert.equal(password.value, "");
});

test("reads the current cookie using the server-rendered cookie name", () => {
    document.cookie = "unrelated=ignore; configured_csrf=current%20token";
    nodes.set('input[name="csrf_token"]', { value: "stale form token" });
    nodes.set('meta[name="csrf-token"]', { content: "stale meta token" });

    assert.equal(getCsrfToken(), "current token");
});

test("falls back to rendered form and meta tokens when the cookie is absent", () => {
    document.cookie = "";
    nodes.set('input[name="csrf_token"]', { value: "form token" });
    nodes.set('meta[name="csrf-token"]', { content: "meta token" });
    assert.equal(getCsrfToken(), "form token");

    nodes.delete('input[name="csrf_token"]');
    assert.equal(getCsrfToken(), "meta token");

    nodes.clear();
    assert.equal(getCsrfToken(), "");
});

test("a cookie name that could not have come from the server is ignored", () => {
    document.cookie = "configured_csrf=cookie token";
    nodes.set('input[name="csrf_token"]', { value: "form token" });

    // A name carrying a cookie-header delimiter would let one cookie forge
    // another via string matching; readCookie() refuses to look it up.
    document.documentElement.dataset.csrfCookieName = "a=b;c";
    assert.equal(getCsrfToken(), "form token");

    document.documentElement.dataset.csrfCookieName = "";
    assert.equal(getCsrfToken(), "form token");

    document.documentElement.dataset.csrfCookieName = "configured_csrf";
});

test("a cookie name is not matched as a suffix of another cookie", () => {
    document.documentElement.dataset.csrfCookieName = "configured_csrf";
    document.cookie = "x_configured_csrf=wrong; configured_csrf=right";
    nodes.clear();

    assert.equal(getCsrfToken(), "right");
});

test("an unescapable cookie value falls back to the raw text", () => {
    document.documentElement.dataset.csrfCookieName = "configured_csrf";
    document.cookie = "configured_csrf=%E0%A4%A";  // truncated percent-escape
    nodes.clear();

    assert.equal(getCsrfToken(), "%E0%A4%A");
});

// The other half of the client-side contract: reading the token is useless if
// the request does not carry it. CSRFMiddleware expects the X-CSRF-Token
// header (middleware/csrf.py), so the exact spelling is the contract - a
// renamed or dropped header turns every submit into a 403 that no
// getCsrfToken() test above would notice.
test("a submitted job carries the token as the X-CSRF-Token header", async () => {
    const calls = [];
    const realFetch = globalThis.fetch;
    globalThis.fetch = (url, options) => {
        calls.push({ url, options });
        return Promise.resolve({ ok: true, json: () => Promise.resolve({ id: "job-1" }) });
    };

    try {
        document.documentElement.dataset.csrfCookieName = "configured_csrf";
        document.cookie = "configured_csrf=header%20token";
        nodes.clear();

        const body = new FormData();
        body.set("url", "https://example.invalid/watch");
        const result = await submitJob(body, getCsrfToken());

        assert.deepEqual(result, { id: "job-1" });
        assert.equal(calls.length, 1);

        const { url, options } = calls[0];
        assert.equal(url, "/api/submit");
        assert.equal(options.method, "POST");
        assert.equal(new Headers(options.headers).get("X-CSRF-Token"), "header token");
        // Same-origin credentials are what makes the double-submit cookie
        // comparison possible at all.
        assert.equal(options.credentials, "same-origin");
        assert.equal(options.body, body);
    } finally {
        globalThis.fetch = realFetch;
    }
});

test("caller-supplied headers do not displace the CSRF header", async () => {
    const calls = [];
    const realFetch = globalThis.fetch;
    globalThis.fetch = (url, options) => {
        calls.push({ url, options });
        return Promise.resolve({ ok: true, json: () => Promise.resolve({}) });
    };

    try {
        await submitJob(new FormData(), "token", { headers: { "X-Requested-With": "fetchly" } });

        const headers = new Headers(calls[0].options.headers);
        assert.equal(headers.get("X-CSRF-Token"), "token");
        assert.equal(headers.get("X-Requested-With"), "fetchly");
    } finally {
        globalThis.fetch = realFetch;
    }
});
