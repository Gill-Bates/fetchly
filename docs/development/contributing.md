# Contributing

fetchly is open to issues and pull requests on
[GitHub](https://github.com/Gill-Bates/fetchly).

## Before you start

For anything beyond a small fix, open an issue first. It saves both sides the work of a
pull request built on an approach that turns out not to fit — especially for anything
touching authentication, the CSRF/anti-bot flow, or the settings allow-list, where the
constraints are easy to miss from the outside.

## Development setup

See [Development Setup](setup.md) for the environment, running the app locally, and
running the test suite.

## Making a change

1. Fork the repository and branch from `main`
2. Make the change
3. Add or update tests — see below
4. Run the test suite locally
5. Open a pull request against `main`

## Code conventions

- **Explain the why, not just the what.** The codebase's docstrings and comments lean
  heavily on *why a design choice was made* — a constraint, a past incident, a
  trade-off — because that is the part a diff cannot show. Match that when you touch a
  module.
- **Settings go through the allow-list.** A new runtime setting needs an entry in
  `_SETTINGS_DEFAULTS` and `_SETTINGS_TYPES` in `app/utils/db.py`, with a parser that
  range-checks the value server-side — never trust client-side validation alone.
- **No native browser dialogs.** Use the shared `confirmModal()` in
  `app/static/js/confirm.js` instead of `confirm()`/`alert()`/`prompt()`.
- **Rate limits are part of the route.** A new state-changing endpoint needs a
  `dependencies=[Depends(rate_limit("N/minute"))]` route dependency sized to what the endpoint costs and what abuse of it
  would achieve — see [Rate Limiting](../security/rate-limiting.md) for the existing
  scale.
- **No CDN dependencies.** Front-end libraries are vendored under
  `app/static/vendor/`, which is what keeps the reference reverse-proxy CSP at
  `script-src 'self'`.

## Tests

| Kind                | Location                                | Run with                                                                    |
| ------------------- | --------------------------------------- | --------------------------------------------------------------------------- |
| Python              | `tests/test_*.py`                       | `pytest`                                                                    |
| Front-end contracts | `tests/js/*.test.mjs`                   | `npm test` — Node, no browser<br>needs `npm ci --prefix tools/ui-lint` once |
| Python lint         | —                                       | `ruff check .`                                                              |
| Python format       | —                                       | `ruff format --check .` — `ruff format .` applies it                        |
| JS lint             | `app/static/js/`, `tests/js/`, `tools/` | `npm run lint:js`                                                           |
| CSS lint            | `app/static/*.css`                      | `npm run lint:css`                                                          |
| Browser audit       | `tools/ui-lint`                         | `npm run ui-lint` — needs a running app                                     |

The linters, `pytest`, and `npm test` all run on every pull request
(`.github/workflows/ci.yml`). Only the browser audit stays a local command — it
needs a live server. Run it before opening a pull request. See
[Development Setup](setup.md) for the device profiles it covers, iPhone and iPad
included.

A change to shared policy modules — `audio/normalization.py`, `audio/naming.py`,
`integrations/lalal/policy.py`, `public_url.py`, the settings parsers in `db.py` — should come with
a test, since these are exactly the modules other parts of the app depend on without
re-checking their invariants.

## Security-sensitive areas

Changes here get closer scrutiny, since a subtle regression is easy to miss in review
and expensive once shipped:

- `middleware/csrf.py`
- `app/auth/session.py`
- `app/routes/auth.py`
- `app/utils/hidden_captcha.py`
- `app/auth/rate_limit.py`
- `app/utils/public_url.py` (host validation)

If your change touches how a request is authenticated, how a cookie is issued, or how a
trust boundary (`FORWARDED_ALLOW_IPS`, the CSRF token, the anti-bot check) is
evaluated, say so explicitly in the pull request description — reviewers should not
have to infer it from the diff.

## Reporting a security issue

Do not open a public issue for a vulnerability. Use
[GitHub Security Advisories](https://github.com/Gill-Bates/fetchly/security/advisories)
instead.

## Documentation

This documentation site lives under `docs/` and is built with Zensical. If your
change affects behaviour a user or operator would need to know about — a new setting, a
changed default, a new environment variable — update the relevant page in the same pull
request.

```bash
pip install $(python tools/pyproject-deps.py docs)
cp CHANGELOG.md docs/changelog.md   # git-ignored copies the navigation expects
cp LICENSE docs/license.md
zensical serve -f zensical.toml
```

The docs toolchain lives in the `docs` extra of `pyproject.toml`, which replaced
`docs/requirements-docs.txt`.

Then open `http://127.0.0.1:8000`. Pages rebuild on save.

## License

By contributing, you agree that your contribution is licensed under the project's
[Mozilla Public License 2.0](https://github.com/Gill-Bates/fetchly/blob/main/LICENSE).
