//
// app/static/js/media-types.js
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

import { AUDIO_TYPE } from "./config.js";

/**
 * Keep the download form's Format and Quality selects within what a source offers.
 * @param {HTMLSelectElement|null} typeSelect
 * @param {HTMLSelectElement|null} qualitySelect
 */
export function initMediaTypeControls(typeSelect, qualitySelect) {
    const snapshot = (select) => [...(select?.options || [])].map((option) => ({
        value: option.value,
        text: option.textContent || "",
        defaultSelected: option.defaultSelected,
    }));
    const typeOptions = snapshot(typeSelect);
    const qualityOptions = snapshot(qualitySelect);
    let audioOnly = false;
    let previousType = "";

    const render = (select, options) => {
        select?.replaceChildren(...options.map(({ value, text, defaultSelected }) => {
            const option = document.createElement("option");
            option.value = value;
            option.textContent = text;
            option.defaultSelected = Boolean(defaultSelected);
            return option;
        }));
    };

    // Audio is always fetched as "max", so the quality choice is locked.
    const syncQuality = () => {
        if (!qualitySelect) return;
        const locked = typeSelect?.value === AUDIO_TYPE;
        if (locked && qualitySelect.options.length > 0) {
            qualitySelect.selectedIndex = 0;
        }
        qualitySelect.disabled = locked;
        qualitySelect.classList.toggle("is-disabled", locked);
    };

    /** @param {unknown} mediaTypes `media_types` of /api/info or of a platform. */
    const apply = (mediaTypes) => {
        const next = Array.isArray(mediaTypes) && mediaTypes.includes(AUDIO_TYPE) && !mediaTypes.includes("video");
        const changed = next !== audioOnly;
        if (changed && typeSelect) {
            if (next) previousType = typeSelect.value;
            audioOnly = next;
            render(typeSelect, next ? typeOptions.filter(({ value }) => value === AUDIO_TYPE) : typeOptions);
            typeSelect.value = next ? AUDIO_TYPE : previousType;
        }
        if (changed) {
            render(qualitySelect, next ? [{ value: "max", text: "Original" }] : qualityOptions);
        }
        syncQuality();
    };

    typeSelect?.addEventListener("change", syncQuality);
    return { apply };
}
