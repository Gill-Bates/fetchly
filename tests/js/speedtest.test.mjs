import assert from "node:assert/strict";
import test from "node:test";

import { describeProgress, formatServerNetwork } from "../../app/static/js/speedtest.js";

test("progress shows the live rate only while measuring a direction", () => {
    assert.deepEqual(describeProgress(null), { phase: "Initializing…", percent: "0%", rate: "" });
    assert.deepEqual(describeProgress({ phase: "download", progress: 0.42, mbps: 93.456 }), {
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
