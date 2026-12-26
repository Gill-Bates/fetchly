<!-- Parent: ../AGENTS.md -->

# docs/stylesheets/ — Documentation Theme Customization

**Purpose:** Custom CSS layered on top of the Material theme of Zensical: fetchly brand colors, dark-mode background matching, and styling for code blocks, admonitions, grid cards, tables and brand assets.

The stylesheet extends the Material theme rather than replacing it, so theme updates keep working.

## Key Files

| File | Purpose |
| --- | --- |
| `extra.css` | The entire customization. Registered via `extra_css:` in `zensical.toml`. |

## For AI Agents

### How theming actually works here
Two things matter and both differ from a plain static site:

1. **The active scheme follows the OS on first visit, then the toggle; either way CSS keys off the attribute, never a media query.** `zensical.toml` declares two palettes — `scheme: default` (light) and `scheme: slate` (dark) — each carrying a `media: "(prefers-color-scheme: …)"` entry so the site opens in the visitor's system scheme, plus a toggle button that overrides it and is then remembered. Whichever wins, Material sets `data-md-color-scheme="default"` or `"slate"` on the document, and CSS keys off that attribute:

   ```css
   [data-md-color-scheme="slate"] {
       --md-default-bg-color: #0f172a;
   }
   ```

   The `media` queries belong on the palettes in `zensical.toml`, not in the stylesheet. `extra.css` contains **no `@media (prefers-color-scheme: dark)` query**, and adding one would not work: it would ignore the visitor's manual toggle and fire against the wrong palette whenever OS preference and toggle disagree. Style off the attribute selector.

2. **There are two families of custom properties, with different jobs.**
   - `--fy-primary`, `--fy-primary-hover` and `--fy-accent` — fetchly's brand tokens, taken from the app (`app/static/style.css`). `--fy-accent` has a lighter value under `slate`.
   - `--md-*` — Material's own variables. Both palettes in `zensical.toml` use `primary`/`accent = "custom"`, so `extra.css` supplies the primary, accent and link colors; the `slate` block also matches the application's dark background.

   There are no `--color-primary`, `--color-text`, `--color-bg` or `--color-accent` variables. Inventing one and setting it changes nothing, because the theme never reads it.

### Existing customizations
| Selector | Purpose |
| --- | --- |
| `:root` | `--fy-primary`, `--fy-primary-hover`, `--fy-accent` |
| `[data-md-color-primary="custom"]`, `[data-md-color-accent="custom"]` | Theme colors and link color for the custom palette |
| `[data-md-color-scheme="slate"] … .md-button` | Readable outline buttons on the dark background |
| `[data-md-color-scheme="slate"]` | Dark background/code/footer colors matching the app |
| `.highlight` | Code block radius only; spacing comes from the theme |
| `.md-typeset .admonition.tip` | Tip accent color from `--fy-accent` |
| `.grid.cards`, `.grid.cards > *`, `:hover` | Grid card layout and hover state |
| `.md-typeset .lg`, `.middle` | Icon sizing/alignment helpers |
| `.md-button` | Button styling |
| `.md-typeset table:not([class])`, `th` | Table styling |
| `.md-clipboard` | Copy-button styling |
| `.mermaid` | Diagram block styling |
| `.fy-platform-icon` | Platform icon rendering, adjusted for the slate scheme |

### Adding a Customization
1. Add the rule to `extra.css` — it is the only stylesheet, and `zensical.toml` loads exactly this one file
2. For anything color-related, decide which family it belongs to: a fetchly brand accent (`--fy-*`) or a Material override (`--md-*`)
3. If it needs a dark variant, add a companion rule under `[data-md-color-scheme="slate"]`
4. Preview both palettes with the toggle in the rendered site
5. Prefer overriding a Material variable over restyling a Material component — the variable survives theme upgrades, a hand-written component rule often does not

### Brand Assets
Scheme-specific images use the `#only-light` / `#only-dark` URL suffix, as the logo on `docs/index.md` does; no custom CSS is needed. Keep both logo variants in sync when replacing branding.

## Dependencies

### Internal
- `/zensical.toml` — registers this file under `extra_css:` and defines the two palettes that drive `[data-md-color-scheme]`
- `/docs/assets/img/` — the logo and platform icons these rules style

### External
- **the Material theme of Zensical:** supplies the `--md-*` variable set, the `data-md-color-scheme` attribute and the component classes being extended

## Manual

### Previewing Changes
```bash
zensical serve -f zensical.toml
```
The config is `zensical.toml` at the repository root.

Toggle between light and dark with the palette switch in the header and check both.

### Finding the Right Variable
Material's variable names are documented upstream and visible in DevTools on any rendered page. Inspect the element, read which `--md-*` variable produces the color, then override that variable rather than the rule that consumes it.

### Common Pitfalls
- **Rule has no effect:** the variable name does not exist. Confirm it in DevTools before defining it.
- **Dark mode not applying:** the rule is under `@media (prefers-color-scheme: dark)` instead of `[data-md-color-scheme="slate"]`
- **Style lost after a theme upgrade:** a Material component class was restyled directly instead of overriding the variable behind it

---

**Last Updated:** 2026-10-26  
**Theme:** Material theme of Zensical  
**Dark Mode:** `[data-md-color-scheme="slate"]`; palettes in `zensical.toml` follow the OS via `prefers-color-scheme` and the toggle overrides it  
**Brand Tokens:** `--fy-primary`, `--fy-primary-hover`, `--fy-accent`
