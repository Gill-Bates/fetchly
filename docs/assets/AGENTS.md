<!-- Parent: ../AGENTS.md -->

# docs/assets/ — Documentation Assets

**Purpose:** Static assets for documentation: logos, icons, screenshots, diagrams, and social media images used in documentation pages.

Assets here are referenced relative to the documentation page: `docs/index.md` uses `![Dashboard](assets/img/screen_2.jpeg)`, while a page one directory below `docs/` uses `![Dashboard](../assets/img/screen_2.jpeg)`. They include both fetchly branding and platform integration graphics (YouTube, TikTok, Instagram, Facebook logos).

## Key Files and Directories

| Item | Purpose |
| --- | --- |
| `favicon.svg` | Browser favicon: displayed in browser tabs and bookmarks |
| `img/` | Main images directory: screenshots, logos, diagrams |
| `img/fetchly_black.svg` | Fetchly logo (black variant): used on light backgrounds |
| `img/fetchly_white.svg` | Fetchly logo (white variant): used on dark backgrounds |
| `img/screen_1.jpeg`, `img/screen_2.jpeg` | Login and Dashboard screenshots, respectively: used on `docs/index.md` |
| `img/lalal_ai.svg` | Lalal.ai service logo: used in stem separation documentation |
| `img/social/` | Platform icons for the Supported Platforms table: YouTube, TikTok, Instagram, Facebook (plain, `_black` and `_white` variants); SoundCloud, Mixcloud, Bandcamp, Apple Podcasts, Vimeo, Dailymotion, Reddit, X (`twitter`), Twitch (`_black` only, inverted in dark mode by `extra.css`) |
| `img/social/*_black.svg`, `*_white.svg` | Platform logos in different color schemes for theme compatibility |

## For AI Agents

### Adding Images to Documentation
1. Place image file in `assets/img/` (organized by feature if many files)
2. Reference relative to the page: for example, `![Dashboard](../assets/img/screen_2.jpeg)` from a page one directory below `docs/`
3. Use descriptive alt text for accessibility
4. Optimize file size before adding (compress PNG/JPEG, minify SVG)

### Image Guidelines
- **Format:** PNG for photos/screenshots, SVG for logos/icons, JPEG for large photos
- **Size:** Optimize for web (max 500KB per image)
- **Resolution:** 2x for retina displays if applicable
- **Accessibility:** Always include descriptive alt text
- **Naming:** Use lowercase, hyphens for spaces (my-screenshot.png)

### SVG Logo Guidelines
- **Variants:** Provide light/dark versions for theme support
- **Optimization:** Use `svgo` tool to minimize file size
- **Viewbox:** Use explicit viewBox for scaling
- **Colors:** Use CSS variables for theme support if embedded in docs

### Adding Social Media Icons
1. Create `platform_black.svg`; the `fy-platform-icon` class inverts it in the dark scheme
2. Place it in `img/social/`
3. Test in light and dark modes

## Dependencies

### Internal
- `/docs/` — Documentation files that reference these assets
- `/zensical.toml` — Configuration specifies asset directories

### External
- **Zensical:** Serves static assets via docs site
- **Image optimization:** Optional (svgo for SVG, imagemin for raster)

## Manual

### Adding Screenshots
```bash
# Take screenshot, crop to relevant area
# Optimize: convert screenshot.png -quality 85 screenshot-optimized.png
# Place in docs/assets/img/
# Existing Dashboard image from a page one directory below docs/:
# ![Dashboard](../assets/img/screen_2.jpeg)
```

### Optimizing SVG Logos
```bash
# Install svgo: npm install -g svgo
# Optimize: svgo logo.svg -o logo-optimized.svg
# Check output quality before committing
```

### Testing Assets in Documentation
```bash
# from the repo root
zensical serve -f zensical.toml   # Preview at http://127.0.0.1:8000
# Navigate to pages using assets
# Verify images load correctly in light and dark modes
```

### Adding Platform Logo
1. Create or source logo in SVG format
2. Optimize with `svgo`
3. Save as `platform_black.svg` in `img/social/`
4. Test in docs with both themes active

---

**Last Updated:** 2026-12-23\
**Formats:** SVG (logos), PNG (screenshots), JPEG (photos)  
**Color Schemes:** Light/dark variants for theme support  
**Optimization:** svgo for SVG, imagemin for raster formats
