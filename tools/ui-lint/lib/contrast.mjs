//
// tools/ui-lint/lib/contrast.mjs
// Copyright (C) 2026 Gill-Bates http://github.com/Gill-Bates
// SPDX-License-Identifier: MPL-2.0
//

// WCAG 2.2 relative luminance and contrast ratio (1.4.3, 1.4.11), used to
// measure --focus-ring against the surfaces (DC-FOCUS-2).

/**
 * Parses `rgb()`, `rgba()` and `color(srgb ...)` computed values into 0-255
 * channels plus alpha. Returns null for anything else.
 * @param {string} value
 * @returns {{ r: number, g: number, b: number, a: number } | null}
 */
export function parseCssColor(value) {
    const text = String(value ?? '').trim();
    const legacy = text.match(/^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:\s*[,/]\s*([\d.]+%?))?\s*\)$/i);
    if (legacy) {
        return { r: Number(legacy[1]), g: Number(legacy[2]), b: Number(legacy[3]), a: parseAlpha(legacy[4]) };
    }
    const srgb = text.match(/^color\(\s*srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+%?))?\s*\)$/i);
    if (srgb) {
        return { r: Number(srgb[1]) * 255, g: Number(srgb[2]) * 255, b: Number(srgb[3]) * 255, a: parseAlpha(srgb[4]) };
    }
    return null;
}

function parseAlpha(raw) {
    if (raw === undefined) return 1;
    return raw.endsWith('%') ? Number.parseFloat(raw) / 100 : Number(raw);
}

/**
 * Composites a translucent colour over an opaque backdrop.
 * @param {{ r: number, g: number, b: number, a: number }} top
 * @param {{ r: number, g: number, b: number }} backdrop
 */
export function flattenColor(top, backdrop) {
    const mix = (fg, bg) => fg * top.a + bg * (1 - top.a);
    return { r: mix(top.r, backdrop.r), g: mix(top.g, backdrop.g), b: mix(top.b, backdrop.b), a: 1 };
}

/**
 * @param {{ r: number, g: number, b: number }} color
 * @returns {number}
 */
export function relativeLuminance({ r, g, b }) {
    const lin = (channel) => {
        const c = channel / 255;
        return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    };
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

/**
 * @param {{ r: number, g: number, b: number }} a
 * @param {{ r: number, g: number, b: number }} b
 * @returns {number}
 */
export function contrastRatio(a, b) {
    const [hi, lo] = [relativeLuminance(a), relativeLuminance(b)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
}
