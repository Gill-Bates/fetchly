//
// app/static/js/confirm.js
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

/**
 * @module confirm
 * In-app confirmation dialog replacing window.confirm() with a styled Bootstrap
 * modal.
 */

import { showToast } from "./toast.js";

const ACCEPT_VARIANTS = new Set(["primary", "danger", "warning", "success"]);
const SAFE_ACCEPT_VARIANTS = new Set(["primary", "success"]);

/**
 * @typedef {{
 *   root: HTMLDivElement,
 *   title: HTMLElement,
 *   message: HTMLElement,
 *   acceptBtn: HTMLButtonElement,
 *   cancelBtn: HTMLButtonElement,
 * }} ConfirmElements
 */

/** @type {ConfirmElements | null} */
let els = null;
/** @type {{ show: () => void, hide: () => void } | null} */
let modalInstance = null;
/** @type {((confirmed: boolean) => void) | null} */
let pendingResolve = null;
/** @type {HTMLElement | null} */
let lastFocused = null;
/** @type {HTMLButtonElement | null} */
let focusTarget = null;
// Bootstrap ignores show() and hide() mid-transition, so both are replayed afterwards.
let closing = false;
let reopen = false;

function settle(confirmed) {
    const resolve = pendingResolve;
    pendingResolve = null;
    if (resolve) {
        resolve(confirmed);
    }
}

function restoreFocus() {
    const target = lastFocused;
    lastFocused = null;
    if (target && document.body.contains(target)) {
        target.focus();
    }
}

/** @returns {ConfirmElements} the single reusable modal node, listeners wired */
function buildModal() {
    const root = document.createElement("div");
    root.className = "modal fade";
    root.id = "confirmModal";
    root.tabIndex = -1;
    root.setAttribute("aria-labelledby", "confirmModalLabel");
    root.setAttribute("aria-hidden", "true");

    const dialog = document.createElement("div");
    dialog.className = "modal-dialog modal-dialog-centered";

    const content = document.createElement("div");
    content.className = "modal-content";

    const header = document.createElement("div");
    header.className = "modal-header";

    const title = document.createElement("h5");
    title.className = "modal-title";
    title.id = "confirmModalLabel";

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn-close";
    closeBtn.setAttribute("data-bs-dismiss", "modal");
    closeBtn.setAttribute("aria-label", "Close dialog");

    header.append(title, closeBtn);

    const body = document.createElement("div");
    body.className = "modal-body";

    const message = document.createElement("p");
    message.className = "mb-0";
    message.id = "confirmModalMessage";
    body.appendChild(message);

    const footer = document.createElement("div");
    footer.className = "modal-footer";

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "btn btn-outline-secondary";
    cancelBtn.setAttribute("data-bs-dismiss", "modal");

    const acceptBtn = document.createElement("button");
    acceptBtn.type = "button";
    acceptBtn.className = "btn btn-primary";

    footer.append(cancelBtn, acceptBtn);

    content.append(header, body, footer);
    dialog.appendChild(content);
    root.appendChild(dialog);
    document.body.appendChild(root);

    acceptBtn.addEventListener("click", () => {
        settle(true);
        modalInstance?.hide();
    });

    root.addEventListener("shown.bs.modal", () => {
        focusTarget?.focus();  // set per call - see confirmModal()
        if (!pendingResolve) modalInstance?.hide();
    });

    root.addEventListener("hide.bs.modal", () => {
        if (root.contains(document.activeElement)) document.activeElement?.blur();
        closing = true;
    });
    // Covers the cancel button, the close icon, Escape and backdrop clicks -
    // every path that is not an explicit confirm resolves to false.
    root.addEventListener("hidden.bs.modal", () => {
        closing = false;
        if (reopen) {
            reopen = false;
            modalInstance?.show();
            return;
        }
        settle(false);
        restoreFocus();
    });

    return { root, title, message, acceptBtn, cancelBtn };
}

/**
 * Ask the user to confirm an action.
 *
 * @param {string | {
 *   message: string,
 *   title?: string,
 *   confirmText?: string,
 *   cancelText?: string,
 *   variant?: "primary" | "danger" | "warning" | "success",
 * }} options - The message, or an options object.
 * @returns {Promise<boolean>} Resolves true when confirmed, false otherwise.
 */
export function confirmModal(options) {
    const config = typeof options === "string" ? { message: options } : { ...options };
    const {
        message = "",
        title = "Please confirm",
        confirmText = "Confirm",
        cancelText = "Cancel",
        variant = "primary",
    } = config;

    if (typeof bootstrap === "undefined" || !bootstrap?.Modal) {
        showToast("Confirmation dialog unavailable - reload the page and try again", "danger");
        return Promise.resolve(false);
    }

    if (!els) {
        els = buildModal();
        modalInstance = bootstrap.Modal.getOrCreateInstance(els.root);
    }

    // A prior dialog still open: treat it as cancelled before reusing the node.
    settle(false);

    els.title.textContent = title;
    els.message.textContent = message;
    els.acceptBtn.textContent = confirmText;
    els.cancelBtn.textContent = cancelText;

    const acceptVariant = ACCEPT_VARIANTS.has(variant) ? variant : "primary";
    els.acceptBtn.className = `btn btn-${acceptVariant}`;

    // A destructive action opens with the cancel button focused so a stray
    // Enter cannot trigger it; a safe action lets the confirm button lead.
    focusTarget = SAFE_ACCEPT_VARIANTS.has(acceptVariant) ? els.acceptBtn : els.cancelBtn;
    const active = document.activeElement;
    if (active instanceof HTMLElement && !els.root.contains(active)) lastFocused = active;

    return new Promise((resolve) => {
        pendingResolve = resolve;
        if (closing) reopen = true;
        else modalInstance.show();
    });
}
