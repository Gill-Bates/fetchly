# API Authentication

fetchly has one authentication mechanism: the session cookie. The API and the web UI
share it.

!!! info "No API tokens"
    There is no bearer token, no API key, and no separate machine scheme. A single-admin
    application with no per-object ownership has nothing a second credential type would
    buy.

## Two modes

| Authentication | Behaviour |
|---|---|
| Disabled (default) | Every endpoint is open; requests run as the internal identity `local` |
| Enabled | Every endpoint except the public ones requires a valid session cookie |

Public regardless of the setting:

| Route | Why |
|---|---|
| `GET /health` | Orchestrator probes |
| `GET /login`, `POST /login` | The login itself |
| `GET /share/{token}` | Share links target people without accounts |
| `GET /static/*`, `GET /favicon.ico`, `GET /flags/{code}.svg` | Assets without user data |

## Logging in

`POST /login` takes a **JSON** body and is CSRF-protected.

```json
{
  "username": "admin",
  "password": "...",
  "form_proof": "<from the login page>",
  "contact_reference": ""
}
```

| Field | Required | Notes |
|---|---|---|
| `username` | yes | 1–128 characters |
| `password` | yes | 1–1024 characters |
| `form_proof` | yes, when authentication is on | Rendered into the login page as a hidden input |
| `contact_reference` | no | Must be empty if sent |

Extra fields are rejected with `422`. With authentication disabled, `POST /login` returns
success without checking the values.

The username and password rules for creating the account are under
[Enabling it](../security/authentication.md#enabling-it).

Response:

```json
{"ok": true, "redirect": "/"}
```

with `Set-Cookie: fetchly_session=...`.

| Failure | Status | Body |
|---|---|---|
| Anti-bot check failed | `400` | `ok: false`, generic "couldn't verify your submission" |
| Wrong credentials | `401` | `Invalid credentials` |
| CSRF failure | `403` | `detail` explains |
| Too many attempts | `429` | Rate limited (5/minute) |

!!! warning "The anti-bot check has a minimum age"
    A login submitted less than **1 second** after the page was served is rejected. A
    script must fetch `/login` first, and wait. Tokens stay valid for 6 hours and are
    not single-use.

## CSRF

`/login`, `/logout`, and the entire `/api` prefix are protected by a double-submit
cookie — not just `/api/submit`. Every `POST`/`PUT`/`PATCH`/`DELETE` under `/api/*`
(settings writes, job cancel/retry/remove-all, cookie import/delete, trim create/delete,
Lalal.ai actions, share link creation, and more) requires the token. Safe methods
(`GET`, `HEAD`, `OPTIONS`) are never checked, protected or not.

1. `GET /login` sets the CSRF cookie and embeds the same value in the page
2. Send it back in the `X-CSRF-Token` header, or as a `csrf_token` form field
3. A mismatch returns `403`

Form-token extraction reads at most 64 KiB and returns `413` for a larger body.
Send `X-CSRF-Token` for uploads so the middleware can validate the token without
buffering the form.

**Cookie name.** With `FETCHLY_BEHIND_HTTPS=1` the cookie is named `__Host-fetchly_csrf`,
otherwise `fetchly_csrf`. The name is fixed at startup from that variable alone; an HTTPS
request scheme does not change it. A script that reads the cookie from a cookie jar must
accept both names, as the example below does. The session cookie always keeps the name
`fetchly_session`.

## Using the session

```bash
curl -b cookies.txt https://fetchly.example.com/api/jobs
```

The cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` when
`FETCHLY_BEHIND_HTTPS=1` or the request arrives over HTTPS.

## Session lifetime

| Limit | Value |
|---|---|
| Absolute | `session_max_days` (1–7, default 7), counted from login |

It is enforced server-side and reflected in the cookie's `Max-Age`. Activity does not
extend it: once the lifetime elapses the client gets `401` (pages redirect to
`/login`) and must log in again.

## Logging out

```bash
curl -b cookies.txt -X POST -H "X-CSRF-Token: $CSRF" https://fetchly.example.com/logout
```

## A complete script

```bash
#!/usr/bin/env bash
set -euo pipefail

BASE="https://fetchly.example.com"
USER="admin"
PASS="..."
JAR="$(mktemp)"
PAGE="$(mktemp)"
trap 'rm -f "$JAR" "$PAGE"' EXIT

# Fetch the login page: CSRF cookie + anti-bot token
curl -sc "$JAR" "$BASE/login" -o "$PAGE"
# Column 6 is the cookie name, column 7 the value; accept the __Host- prefix too
CSRF="$(awk '$6 ~ /^(__Host-)?fetchly_csrf$/ {print $7}' "$JAR")"
PROOF="$(grep -oP 'name="form_proof"[^>]*value="\K[^"]+' "$PAGE")"

# The time trap rejects anything faster than a second
sleep 1.5

curl -sb "$JAR" -c "$JAR" -X POST "$BASE/login" \
  -H "Content-Type: application/json" \
  -H "X-CSRF-Token: $CSRF" \
  -d "$(jq -nc --arg u "$USER" --arg p "$PASS" --arg c "$PROOF" \
        '{username:$u, password:$p, form_proof:$c, honeypot:""}')" \
  >/dev/null

# Authenticated from here on
curl -sb "$JAR" "$BASE/api/jobs?limit=5" | jq .
```

!!! tip "Scripting an instance you control"
    On a private network with nothing untrusted able to reach the port, leaving
    authentication off removes the login flow entirely. That is a deliberate trade —
    see [Best Practices](../security/best-practices.md).

## Rate limits on auth routes

| Route | Limit |
|---|---|
| `GET /login` | 20/minute |
| `POST /login` | 5/minute |
| `POST /logout` | 20/minute |

Limits are per client IP, so `FORWARDED_ALLOW_IPS` must name your proxy or every client
shares one bucket. See [Rate Limiting](../security/rate-limiting.md).
