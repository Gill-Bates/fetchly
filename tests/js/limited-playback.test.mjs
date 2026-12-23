//
// tests/js/limited-playback.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

// Under the Source and AV1 output formats, a download keeps a codec and
// container the user's phone may not open. The job list has to say so: a .webm
// must look like a choice, not like a broken file.

import assert from "node:assert/strict";
import test from "node:test";

// jobs.js pulls in config.js and utils.js, which read bootstrap data off the
// document at import time, and runs its own init() on import too - deferred
// via DOMContentLoaded when readyState is "loading". Without that, init()
// would run inline in this test process ahead of the null guard, dragging in
// whatever bootstrap-JSON parsing and event wiring it does before returning.
globalThis.document = {
    cookie: "",
    readyState: "loading",
    documentElement: { dataset: { lalalMaxDurationSeconds: "600", statusContract: "{\"downloadable\":[\"analysis\",\"analysis_done\",\"done\"],\"cancellable\":[\"downloading\",\"processing\",\"queued\",\"transcoding\"],\"retryable\":[\"cancelled\",\"error\"],\"terminal\":[\"analysis_done\",\"cancelled\",\"done\",\"error\"],\"progress\":[\"downloading\",\"transcoding\"],\"meta\":{\"analysis\":{\"label\":\"Analyzing\",\"color\":\"primary\"},\"analysis_done\":{\"label\":\"Done\",\"color\":\"success\"},\"cancelled\":{\"label\":\"Cancelled\",\"color\":\"secondary\"},\"done\":{\"label\":\"Done\",\"color\":\"success\"},\"downloading\":{\"label\":\"Downloading\",\"color\":\"primary\"},\"error\":{\"label\":\"Error\",\"color\":\"danger\"},\"processing\":{\"label\":\"Preparing\",\"color\":\"primary\"},\"queued\":{\"label\":\"Queued\",\"color\":\"primary\"},\"transcoding\":{\"label\":\"Transcoding\",\"color\":\"primary\"}}}" } },
    addEventListener() { },
    querySelector() {
        return null;
    },
    getElementById() {
        return null;
    },
};
globalThis.window = { matchMedia: () => ({ matches: false, addEventListener() { } }) };

const { buildJobCard, hasLimitedPlayback, patchJobCard } = await import("../../app/static/js/jobs.js");

test("H.264 in MP4 plays everywhere", () => {
    assert.equal(
        hasLimitedPlayback({ type: "video", codec: "h264", filename: "/data/j/Clip (maxQuality).mp4" }),
        false,
    );
});

test("AV1 and VP9 are flagged whatever the container says", () => {
    assert.equal(
        hasLimitedPlayback({ type: "video", codec: "av1", filename: "/data/j/Clip.mkv" }),
        true,
    );
    assert.equal(
        hasLimitedPlayback({ type: "video", codec: "vp9", filename: "/data/j/Clip.webm" }),
        true,
    );
});

test("an H.264 stream in a Matroska container is still flagged", () => {
    // Safari refuses the container, not the codec.
    assert.equal(
        hasLimitedPlayback({ type: "video", codec: "h264", filename: "/data/j/Clip.mkv" }),
        true,
    );
});

test("mov and m4v are as universal as mp4, and avc1 is the same codec as h264", () => {
    assert.equal(
        hasLimitedPlayback({ type: "video", codec: "avc1", filename: "/data/j/Clip.mov" }),
        false,
    );
    assert.equal(
        hasLimitedPlayback({ type: "video", codec: "h264", filename: "/data/j/Clip.m4v" }),
        false,
    );
});

test("codec and extension are matched case-insensitively", () => {
    assert.equal(
        hasLimitedPlayback({ type: "video", codec: "H264", filename: "/data/j/Clip.MP4" }),
        false,
    );
    assert.equal(
        hasLimitedPlayback({ type: "video", codec: "H264", filename: "/data/j/Clip.MKV" }),
        true,
    );
});

test("a safe container is not flagged just because the codec was not read", () => {
    // The container alone is enough to know playback is universal; codec is
    // the extra signal, not a required one.
    assert.equal(
        hasLimitedPlayback({ type: "video", codec: "", filename: "/data/j/Clip.mp4" }),
        false,
    );
});

test("audio jobs are never flagged", () => {
    assert.equal(
        hasLimitedPlayback({ type: "audio", codec: "opus", filename: "/data/j/Track.source.webm" }),
        false,
    );
});

test("a job without a finished file yet is not flagged", () => {
    assert.equal(hasLimitedPlayback({ type: "video", codec: "", filename: "" }), false);
    assert.equal(hasLimitedPlayback({ type: "video" }), false);
});

test("the first live update keeps the mounted primary action", () => {
    class Node {
        dataset = {};
        className = "";
        classList = { add() { }, remove() { }, toggle() { }, contains: () => false };
        children = [];
        setAttribute() { }
        addEventListener() { }
        append(...nodes) { this.children.push(...nodes); }
        appendChild(node) { this.children.push(node); return node; }
        replaceChildren(...nodes) { this.children = nodes; }
        querySelector() { return null; }
    }
    globalThis.HTMLElement = Node;
    Object.assign(globalThis.document, {
        createElement: () => new Node(),
        createDocumentFragment: () => new Node(),
        createTextNode: () => new Node(),
    });

    const job = { id: "j1", type: "video", status: "downloading" };
    const card = buildJobCard(job);
    const wrap = card.children.find((child) => child.className === "job-item__primary-action");
    const button = wrap.children[0];
    card.querySelector = (selector) => (selector === ".job-item__primary-action" ? wrap : null);

    patchJobCard(card, { ...job, progress: 10 });

    assert.equal(wrap.children[0], button);
});
