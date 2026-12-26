<!-- Parent: ../AGENTS.md -->

# docs/ — Documentation

**Purpose:** Zensical-built user documentation covering installation, API, configuration, security, troubleshooting, and working from source.

This is user documentation, not architecture documentation: no component design, internal algorithms, design rationale, or build and release pipeline internals. Contributor knowledge belongs in the `AGENTS.md` files.

The documentation site is the single source of truth for users: how to run fetchly, configure it, integrate it with external services (Lalal.ai), handle platform cookies, understand the REST API, and troubleshoot common issues.

## Key Files

| File | Purpose |
| --- | --- |
| `index.md` | Documentation homepage: overview, feature highlights, quick links to major sections |
| `troubleshooting.md` | Troubleshooting guide: common issues (job stuck, login fails, cookies rejected) and solutions |
| `changelog.md`, `license.md` | Not in the repo: the docs workflow copies `CHANGELOG.md` / `LICENSE` here before the build; they appear under the `Project` nav entry |

## Subdirectories

| Directory | Purpose |
| --- | --- |
| `getting-started/` | `installation.md`, `docker.md`, `quick-start.md`, `first-steps.md` |
| `configuration/` | `environment.md`, `settings.md`, `storage.md`, `resources.md`, `reverse-proxy.md` (singular). `environment.md` is the authoritative env-var reference — link to it, never restate its table |
| `api/` | `overview.md`, `endpoints.md`, `authentication.md` |
| `features/` | `downloads.md`, `video-codecs.md`, `jobs.md`, `bpm.md`, `trimming.md`, `stems.md`, `cookies.md`, `sharing.md` |
| `security/` | `overview.md`, `authentication.md`, `anti-bot.md`, `rate-limiting.md`, `best-practices.md` |
| `development/` | `setup.md`, `contributing.md` |
| `assets/` | Static assets for docs (images, diagrams, screenshots) |
| `stylesheets/` | Custom CSS for documentation site theme customization |

## For AI Agents

### Working on User Documentation
- **Adding a guide:** Create `.md` file in appropriate subdirectory. Check the existing filename first — the reverse-proxy page is `configuration/reverse-proxy.md`, singular
- **Markdown style:** Use Markdown 1.0 headings (# for h1, ## for h2); code blocks with triple backticks and language (```bash, ```python)
- **Markdown features:** Admonitions (`!!! note "Title"` for info boxes), tabs for platform-specific instructions, collapsible sections (`??? example`)
- **Images:** Place in `assets/img/`; reference relative to the page: `![Dashboard](assets/img/screen_2.jpeg)` from `docs/index.md`, or `![Dashboard](../assets/img/screen_2.jpeg)` from a page one directory below `docs/`
- **Cross-linking:** Use `[text](../other-section/page.md)` or `[text](index.md#anchor)`
- **Update nav:** Edit `nav` in `/zensical.toml` to add a new page to the navigation tree

### Working on API Documentation
- **Endpoint docs:** Create file in `api/` (e.g., `api/jobs.md` for job endpoints)
- **Format:** Use tables for parameters, code blocks for example curl commands and JSON responses
- **Test examples:** Verify that curl/HTTP examples work against running server before documenting
- **Versioning:** Note if endpoint is new in a specific version (e.g., "Added in v1.2.0")

### Working on Developer Guides
- **Setup guide:** `development/setup.md` covers local environment, dependencies, virtual env
- **Contributing:** `development/contributing.md` — code style, PR process
- **Testing:** there is no `development/testing.md`. Test invocation is documented in `development/AGENTS.md` and `setup.md`; add the page before linking to it

### Building and Deploying Docs
- **Local preview:** `zensical serve -f zensical.toml` from the repo root (http://127.0.0.1:8000)
- **Build static site:** `zensical build -f zensical.toml --strict --clean` generates `site/`
- **Configuration:** `zensical.toml` at the repository root, with `docs_dir = "docs"`
- **`AGENTS.md` files are never published.** `exclude_docs` in `zensical.toml` filters them out at any depth
- **Broken links and heading anchors fail the strict build** (`[project.validation]`)
- **Deployment:** GitHub Pages, via `.github/workflows/docs-build.yml` on push to `main` (path-filtered to `docs/**`, `CHANGELOG.md`, `LICENSE`, `zensical.toml`, `pyproject.toml`, `tools/pyproject-deps.py`, `.trivyignore`, the Trivy report scripts in `.github/scripts/` and the workflow itself) or manually; there is no `workflow_run` trigger. Pull requests (same path filter) only build and scan, they never deploy. A `resolve` job freezes the docs environment once and both build and scan use that file. The build runs `zensical build --config-file zensical.toml --strict --clean` and a lychee link check over `site/`; `deploy` needs both `build` and `security-scan` (Trivy on the frozen requirements, CRITICAL/HIGH)
- **Theme:** Zensical `classic` variant (Material look); customization via `zensical.toml` and `stylesheets/`

### Common Patterns
- **Callout blocks:** Use admonitions for warnings, tips, notes
  ```markdown
  !!! warning "Important"
      This action cannot be undone.
  ```
- **Code blocks with highlighting:**
  ```python
  # Python code highlighted
  import fetchly
  ```
- **Tabs for platform differences:**
  ```markdown
  === "Linux"
      docker run fetchly
  === "macOS"
      docker run --platform linux/amd64 fetchly
  ```
- **Collapsible sections:**
  ```markdown
  ??? example "View example"
      Content here, collapsed by default
  ```

## Dependencies

### Internal
- `/app/` — Backend code being documented
- `/tests/` — Test examples sometimes included in docs
- `../pyproject.toml` — Project version (referenced in getting-started)
- `../CHANGELOG.md` — Release notes linked from docs

### External
- **Zensical:** site generator and theme, pinned exactly in the `docs` extra
- **Python:** Python 3.14, as in CI
- **CI/CD:** GitHub Pages (hosting), `.github/workflows/docs-build.yml` (build, scan and deploy on main push)

## Manual

### Building Docs Locally
```bash
python tools/pyproject-deps.py docs > requirements-docs.txt
pip install -r requirements-docs.txt            # Zensical only, no runtime dependencies
zensical serve -f zensical.toml                 # Live preview on http://127.0.0.1:8000
```

### Building Static Site
```bash
cp CHANGELOG.md docs/changelog.md && cp LICENSE docs/license.md
zensical build -f zensical.toml --strict --clean   # Generates site/
```

### Adding a New Documentation Page
1. Create `.md` file in appropriate subdirectory (e.g., `docs/configuration/new-feature.md`)
2. Write content using Markdown
3. Update `nav` in `zensical.toml` (paths are relative to `docs/`):
   ```toml
   { "Configuration" = [
     { "New Feature" = "configuration/new-feature.md" },
   ] },
   ```
4. Run `zensical serve -f zensical.toml` to preview
5. Commit and push to main (GitHub Actions auto-deploys)

### Updating API Documentation
1. Edit/create file in `docs/api/`
2. Test all curl examples against running server
3. Update the endpoint path, parameters, response structure if you change the backend
4. Include error examples (400, 401, 500 responses)
5. Note version introduced (e.g., "Available since v1.2.0")

### Viewing Last-Updated Dates
- `[project.plugins.git-revision-date-localized]` in `zensical.toml` adds revision dates to each page
- Needs full Git history (`fetch-depth: 0` in the workflow)
- `changelog.md` and `license.md` are copied at build time and listed under its `exclude`; add any other copied page there

---

**Last Updated:** 2026-11-17  
**Site Generator:** Zensical  
**Hosted:** GitHub Pages (https://gill-bates.github.io/fetchly/)  
**Build Trigger:** Push to `main` via `.github/workflows/docs-build.yml`  
**Config Location:** `zensical.toml`
