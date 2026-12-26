//
// tests/js/cookie-paste-modal.test.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { FakeElement, findByClass, installFakeDom } from "./helpers/fake-dom.mjs";

// cookie-paste.js builds its dialog node once and reuses it for every call,
// so the body is never reset between tests here.
const { body, activeElement, modalCalls } = installFakeDom();
// toast.js, which reports late rejections, animates its entry.
globalThis.requestAnimationFrame ??= () => 0;
globalThis.window.setTimeout = () => 0;

const { openCookiePasteDialog } = await import("../../app/static/js/cookie-paste.js");

function dialogParts() {
    const root = body.children.find((child) => child.id === "cookiePasteModal");
    return {
        root,
        title: findByClass(root, "cookie-connect-title"),
        subtitle: findByClass(root, "cookie-connect-subtitle"),
        platformBadge: findByClass(root, "cookie-connect-platform"),
        platformIcon: findByClass(root, "platform-pill__icon"),
        steps: findByClass(root, "cookie-paste-steps"),
        textarea: findByClass(root, "cookie-paste-input"),
        formats: findByClass(root, "cookie-connect-formats"),
        hint: findByClass(root, "cookie-paste-hint"),
        error: findByClass(root, "cookie-paste-error"),
        cancelBtn: findByClass(root, "cookie-connect-actions").children[0],
        saveBtn: findByClass(root, "cookie-connect-save"),
        saveLabel: findByClass(root, "cookie-connect-save").children[1],
    };
}

function type(textarea, value) {
    textarea.value = value;
    textarea.dispatchEvent("input");
}

test("opens with the platform's name and instructions", async () => {
    const pending = openCookiePasteDialog({
        platform: "youtube",
        label: "YouTube",
        onSubmit: async () => { },
    });
    const {
        root,
        title,
        subtitle,
        platformBadge,
        platformIcon,
        steps,
        textarea,
        formats,
        hint,
        saveBtn,
    } = dialogParts();

    assert.equal(title.textContent, "Connect YouTube");
    assert.match(subtitle.textContent, /signed-in YouTube session/);
    assert.equal(root.getAttribute("data-cookie-platform"), "youtube");
    assert.match(platformBadge.className, /platform-pill--youtube/);
    assert.match(platformIcon.className, /platform-pill__icon--youtube/);
    assert.match(textarea.placeholder, /youtube\.com.*SID=/);
    assert.equal(steps.children.length, 5);
    assert.match(steps.children[0].textContent, /www\.youtube\.com/);
    // Aiming at the page request is how this paste comes up empty: a service
    // worker answers it and the dev tools show only provisional headers.
    assert.match(steps.children[1].textContent, /Fetch\/XHR/);
    assert.match(steps.children[3].textContent, /Copy as cURL/);
    assert.deepEqual(
        formats.children.map((format) => format.textContent),
        ["cURL", "fetch", "Cookie header", "JSON"],
    );
    assert.match(hint.textContent, /Fetch\/XHR requests/);
    // Nothing pasted yet, so there is nothing to save.
    assert.equal(saveBtn.disabled, true);
    assert.equal(activeElement.current, textarea);

    root.dispatchEvent("hidden.bs.modal");
    assert.equal(await pending, false);
});

test("hands the trimmed paste to the submit handler and closes", async () => {
    const seen = [];
    const pending = openCookiePasteDialog({
        platform: "instagram",
        label: "Instagram",
        onSubmit: async (text) => {
            seen.push(text);
        },
    });
    const { textarea, saveBtn } = dialogParts();

    type(textarea, "  sessionid=abc; csrftoken=t  ");
    assert.equal(saveBtn.disabled, false);

    const hidesBefore = modalCalls.hide;
    saveBtn.click();

    assert.equal(await pending, true);
    assert.deepEqual(seen, ["sessionid=abc; csrftoken=t"]);
    assert.equal(modalCalls.hide, hidesBefore + 1);
});

test("while a submit is in flight the dialog is locked against a second one", async () => {
    let releaseSubmit;
    const pending = openCookiePasteDialog({
        platform: "youtube",
        label: "YouTube",
        onSubmit: () => new Promise((resolve) => {
            releaseSubmit = resolve;
        }),
    });
    const { textarea, saveBtn, cancelBtn, saveLabel } = dialogParts();

    type(textarea, "LOGIN_INFO=a; SAPISID=b");
    saveBtn.click();

    assert.equal(saveBtn.disabled, true, "cannot double-submit while busy");
    assert.equal(cancelBtn.disabled, true, "cannot dismiss mid-request via the button");
    assert.equal(textarea.readOnly, true, "the pasted text cannot be edited mid-request");
    assert.equal(saveLabel.textContent, "Checking\u2026");

    releaseSubmit();
    await pending;

    assert.equal(cancelBtn.disabled, false);
    assert.equal(textarea.readOnly, false);
    assert.equal(saveLabel.textContent, "Save cookies");
});

test("a rejected paste keeps the dialog open with the text and the reason", async () => {
    const pending = openCookiePasteDialog({
        platform: "youtube",
        label: "YouTube",
        onSubmit: async () => {
            throw new Error("No login cookie in this paste");
        },
    });
    const { root, textarea, error, saveBtn } = dialogParts();

    type(textarea, "PREF=f6=4");
    const hidesBefore = modalCalls.hide;
    saveBtn.click();
    await new Promise((resolve) => setImmediate(resolve));

    // The whole point: a paste the user cannot easily reproduce is not thrown
    // away just because the server said no.
    assert.equal(modalCalls.hide, hidesBefore);
    assert.equal(error.textContent, "No login cookie in this paste");
    assert.equal(error.classList.contains("d-none"), false);
    assert.equal(textarea.value, "PREF=f6=4");
    assert.equal(saveBtn.disabled, false);

    assert.equal(textarea.getAttribute("aria-describedby"), error.id);
    assert.equal(error.id, "cookiePasteError");
    assert.equal(textarea.getAttribute("aria-invalid"), "true");
    type(textarea, "LOGIN_INFO=corrected");
    assert.equal(textarea.getAttribute("aria-invalid"), "false");
    assert.equal(error.textContent, "");
    assert.equal(textarea.value, "LOGIN_INFO=corrected");

    root.dispatchEvent("hidden.bs.modal");
    assert.equal(await pending, false);
});

test("reopening clears the previous paste, error and steps", async () => {
    // Produce the dirty state here rather than inheriting it from the
    // previous test, so this case survives reordering and
    // --test-name-pattern runs.
    const dirty = openCookiePasteDialog({
        platform: "youtube",
        label: "YouTube",
        onSubmit: async () => {
            throw new Error("No login cookie in this paste");
        },
    });
    const stale = dialogParts();
    type(stale.textarea, "PREF=f6=4");
    stale.saveBtn.click();
    await new Promise((resolve) => setImmediate(resolve));
    assert.notEqual(stale.error.textContent, "");
    stale.root.dispatchEvent("hidden.bs.modal");
    assert.equal(await dirty, false);

    const pending = openCookiePasteDialog({
        platform: "tiktok",
        label: "TikTok",
        onSubmit: async () => { },
    });
    const { root, title, steps, textarea, error } = dialogParts();

    assert.equal(title.textContent, "Connect TikTok");
    assert.equal(textarea.value, "");
    assert.equal(error.textContent, "");
    assert.equal(textarea.getAttribute("aria-invalid"), "false");
    assert.equal(steps.children.length, 5);
    assert.match(steps.children[0].textContent, /www\.tiktok\.com/);

    root.dispatchEvent("hidden.bs.modal");
    assert.equal(await pending, false);
});

test("reuses the dialog with the correct branding for all four platforms", async () => {
    for (const [platform, label] of [
        ["youtube", "YouTube"],
        ["tiktok", "TikTok"],
        ["instagram", "Instagram"],
        ["facebook", "Facebook"],
    ]) {
        const pending = openCookiePasteDialog({ platform, label, onSubmit: async () => { } });
        const { root, title, platformBadge, platformIcon, textarea } = dialogParts();

        assert.equal(root.getAttribute("data-cookie-platform"), platform);
        assert.equal(title.textContent, `Connect ${label}`);
        assert.match(platformBadge.className, new RegExp(`platform-pill--${platform}`));
        assert.match(platformIcon.className, new RegExp(`platform-pill__icon--${platform}`));
        assert.match(textarea.placeholder, new RegExp(`www\\.${platform}\\.com`));

        root.dispatchEvent("hidden.bs.modal");
        assert.equal(await pending, false);
    }
});

test("a late response from a dismissed dialog cannot close the next one", async () => {
    // The dialog node and its state are shared. Escape and the backdrop stay
    // live while a submit is in flight, so this sequence is reachable.
    let releaseFirst;
    const firstDone = new Promise((resolve) => {
        releaseFirst = resolve;
    });

    const firstPending = openCookiePasteDialog({
        platform: "youtube",
        label: "YouTube",
        onSubmit: () => firstDone,
    });
    const first = dialogParts();
    type(first.textarea, "LOGIN_INFO=a; SAPISID=b");
    first.saveBtn.click();

    // Dismissed while the request is still running.
    first.root.dispatchEvent("hidden.bs.modal");
    assert.equal(await firstPending, false);

    let secondSubmitted = false;
    const secondPending = openCookiePasteDialog({
        platform: "instagram",
        label: "Instagram",
        onSubmit: async () => {
            secondSubmitted = true;
        },
    });
    const second = dialogParts();
    type(second.textarea, "sessionid=abc");
    const hidesBefore = modalCalls.hide;

    releaseFirst();
    await new Promise((resolve) => setImmediate(resolve));

    // The first dialog's answer belongs to nothing on screen any more.
    assert.equal(modalCalls.hide, hidesBefore);
    assert.equal(second.title.textContent, "Connect Instagram");
    assert.equal(second.textarea.value, "sessionid=abc");
    assert.equal(second.saveBtn.disabled, false);
    assert.equal(secondSubmitted, false);

    second.root.dispatchEvent("hidden.bs.modal");
    assert.equal(await secondPending, false);
});

test("a rejection arriving after dismissal is still reported", async () => {
    let rejectSubmit;
    const pending = openCookiePasteDialog({
        platform: "youtube",
        label: "YouTube",
        onSubmit: () => new Promise((_, reject) => {
            rejectSubmit = reject;
        }),
    });
    const { root, textarea, saveBtn } = dialogParts();

    type(textarea, "PREF=f6=4");
    saveBtn.click();
    root.dispatchEvent("hidden.bs.modal");
    assert.equal(await pending, false);

    rejectSubmit(new Error("No login cookie in this paste"));
    await new Promise((resolve) => setImmediate(resolve));

    assert.equal(
        findByClass(body, "fx-toast__message")?.textContent,
        "Connect YouTube: No login cookie in this paste",
    );
});

test("the dialog is wired for assistive tech", async () => {
    const pending = openCookiePasteDialog({
        platform: "youtube",
        label: "YouTube",
        onSubmit: async () => { },
    });
    const { root, subtitle, steps, error } = dialogParts();

    assert.equal(root.getAttribute("aria-labelledby"), "cookiePasteModalLabel");
    assert.equal(root.getAttribute("aria-describedby"), "cookiePasteModalDescription");
    assert.equal(subtitle.id, "cookiePasteModalDescription");
    assert.equal(error.getAttribute("role"), "alert");
    assert.equal(steps.getAttribute("aria-label"), "How to copy YouTube cookies");

    root.dispatchEvent("hidden.bs.modal");
    assert.equal(await pending, false);
});

test("without Bootstrap the caller gets a readable reason", async () => {
    const savedBootstrap = globalThis.bootstrap;
    delete globalThis.bootstrap;
    try {
        await assert.rejects(
            openCookiePasteDialog({ platform: "youtube", label: "YouTube", onSubmit: async () => { } }),
            /reload the page/,
        );
    } finally {
        globalThis.bootstrap = savedBootstrap;
    }
});

test("hide releases modal focus before aria-hidden and restores the trigger afterwards", async () => {
    const trigger = new (Object.getPrototypeOf(body).constructor)("button");
    body.appendChild(trigger);
    trigger.focus();
    const pending = openCookiePasteDialog({ platform: "youtube", label: "YouTube", onSubmit: async () => {} });
    const { root, textarea } = dialogParts();
    textarea.blur = () => { activeElement.current = body; };
    root.dispatchEvent("hide.bs.modal");
    assert.equal(root.contains(activeElement.current), false);
    root.setAttribute("aria-hidden", "true");
    root.dispatchEvent("hidden.bs.modal");
    assert.equal(await pending, false);
    assert.equal(activeElement.current, trigger);
});

test("settings cancellation restores the cookie invoker only after it is enabled", async () => {
    for (const blursOnDisable of [true, false]) {
        const trigger = new FakeElement("button");
        body.appendChild(trigger);
        trigger.focus();
        let disabled = false;
        Object.defineProperty(trigger, "disabled", {
            get: () => disabled,
            set: (value) => {
                disabled = value;
                if (value && blursOnDisable && activeElement.current === trigger) activeElement.current = body;
            },
        });
        const source = readFileSync(new URL("../../app/static/js/settings.js", import.meta.url), "utf8");
        const context = { openCookiePasteDialog,
            cookieTileElements: () => ({ pasteBtn: trigger, section: { querySelector: () => ({ textContent: "YouTube" }) } }) };
        runInNewContext(source.slice(source.indexOf("function setCookieTileBusy("), source.indexOf("async function removeCookieFile(")), context);
        const operation = context.pasteCookies("youtube");
        const { root, textarea } = dialogParts();
        textarea.blur = () => { activeElement.current = body; };
        root.dispatchEvent("hide.bs.modal");
        root.dispatchEvent("hidden.bs.modal");
        assert.equal(trigger.disabled, true);
        assert.equal(activeElement.current, body, "hidden cannot focus a disabled invoker");
        await operation;
        assert.equal(trigger.disabled, false);
        assert.equal(activeElement.current, trigger);
        trigger.remove();
    }
});

test("deferred focus respects connection, enabled state, newer focus and newer openings", async () => {
    for (const nextState of ["ready", "removed", "disabled", "new-focus", "new-opening"]) {
        const trigger = new FakeElement("button");
        body.appendChild(trigger);
        trigger.focus();
        trigger.disabled = true;
        let release;
        const readinessPromise = new Promise((resolve) => { release = resolve; });
        const pending = openCookiePasteDialog({ platform: "youtube", label: "YouTube", readinessPromise, onSubmit: async () => {} });
        const { root, textarea } = dialogParts();
        textarea.blur = () => { activeElement.current = body; };
        root.dispatchEvent("hide.bs.modal");
        root.dispatchEvent("hidden.bs.modal");
        assert.equal(await pending, false, "dialog settles before readiness");
        assert.equal(activeElement.current, body);
        trigger.disabled = nextState === "disabled";
        let newer;
        let expected = body;
        if (nextState === "removed") trigger.remove();
        if (nextState === "ready") expected = trigger;
        if (nextState === "new-focus") {
            expected = new FakeElement("button");
            body.appendChild(expected);
            expected.focus();
        }
        if (nextState === "new-opening") {
            newer = openCookiePasteDialog({ platform: "instagram", label: "Instagram", onSubmit: async () => {} });
            expected = textarea;
        }
        release();
        await readinessPromise;
        assert.equal(activeElement.current, expected, nextState);
        if (newer) {
            root.dispatchEvent("hide.bs.modal");
            root.dispatchEvent("hidden.bs.modal");
            await newer;
        }
        trigger.remove();
    }
});

test("a reopen during hide owns focus and survives an older invoker release", async () => {
    const trigger = new FakeElement("button");
    body.appendChild(trigger);
    trigger.focus();
    trigger.disabled = true;
    let release;
    const readinessPromise = new Promise((resolve) => { release = resolve; });
    const first = openCookiePasteDialog({ platform: "youtube", label: "YouTube", readinessPromise, onSubmit: async () => {} });
    const { root, textarea } = dialogParts();
    textarea.blur = () => { activeElement.current = body; };
    root.dispatchEvent("hide.bs.modal");
    const second = openCookiePasteDialog({ platform: "instagram", label: "Instagram", onSubmit: async () => {} });
    assert.equal(await first, false);
    root.dispatchEvent("hidden.bs.modal");
    assert.equal(activeElement.current, textarea);
    trigger.disabled = false;
    release();
    await readinessPromise;
    assert.equal(activeElement.current, textarea);
    assert.equal(root.getAttribute("data-cookie-platform"), "instagram");
    root.dispatchEvent("hide.bs.modal");
    root.dispatchEvent("hidden.bs.modal");
    assert.equal(await second, false);
    trigger.remove();
});

test("a successful paste during show is hidden once Bootstrap finishes the transition", async () => {
    const savedBootstrap = globalThis.bootstrap;
    let transitioning = false;
    let hidden = false;
    let root;
    globalThis.bootstrap = {
        Modal: {
            getOrCreateInstance(element) {
                root = element;
                return {
                    show() { transitioning = true; },
                    hide() {
                        if (transitioning) return;
                        root.dispatchEvent("hide.bs.modal");
                        hidden = true;
                        root.dispatchEvent("hidden.bs.modal");
                    },
                };
            },
        },
    };
    try {
        const { openCookiePasteDialog: open } = await import("../../app/static/js/cookie-paste.js?transition-test");
        const pending = open({ platform: "youtube", label: "YouTube", onSubmit: async () => {} });
        const textarea = findByClass(root, "cookie-paste-input");
        textarea.blur = () => { activeElement.current = body; };
        type(textarea, "session=example");
        findByClass(root, "cookie-connect-save").click();
        assert.equal(await pending, true);
        assert.equal(hidden, false, "Bootstrap ignores hide during show");
        transitioning = false;
        root.dispatchEvent("shown.bs.modal");
        assert.equal(hidden, true);
        assert.equal(textarea.value, "", "session cookies leave the hidden DOM");
    } finally {
        globalThis.bootstrap = savedBootstrap;
    }
});
