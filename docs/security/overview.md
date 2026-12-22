# Security Overview

fetchly is built to be exposed to a network you do not fully control — but only after
you have turned authentication on.

## Threat model

fetchly is a **single-identity** application. There is at most one credential and no
per-job ownership, so authentication is the whole authorization story: whoever holds
the session sees every job. Adding more accounts would require an owner column and
per-job filtering before that stops being true.

What the design assumes:

| Assumption | Consequence |
|---|---|
| One admin, no roles | A session is full access |
| The data volume is trusted storage | Cookie jars and the Lalal.ai key live there in usable form |
| TLS is terminated by a proxy | The app itself speaks plain HTTP |
| Exactly one application process | The queue and event broker are in-memory |

## Defense in depth

| Layer | Mechanism |
|---|---|
| Authentication | Optional login; PBKDF2-HMAC-SHA256, 200,000 iterations, per-username salt and a key-derived pepper |
| Sessions | HMAC-signed cookie, `HttpOnly`, `SameSite=Lax`, `Secure` behind HTTPS |
| Session lifetime | Absolute, 1–7 days from login (default 7); not extended by activity |
| CSRF | Double-submit cookie on state-changing requests to `/login`, `/logout`, and `/api/*` |
| Security headers | Content-Security-Policy and related headers on every response, see [below](#security-headers) |
| Anti-bot | Invisible honeypot plus a signed time-trap token on the public login |
| Rate limiting | Per-route, per-client-IP limits on the routes that do work |
| Proxy trust | Explicit `FORWARDED_ALLOW_IPS`; wildcards rejected |
| Input validation | Pydantic models, allow-listed settings keys, server-side range checks |
| Path safety | Job paths resolved against the data directory; traversal rejected |
| Share links | 128-bit tokens, use limits, one indistinguishable failure response |
| Container | Non-root runtime user, root-owned read-only application code, `no-new-privileges` |

## The fresh-install state

!!! danger "A new instance is unauthenticated"
    Authentication is **off** on first start and there is no built-in account. Anyone
    who can reach the port can queue downloads, read every finished file, import
    cookies, and spend your Lalal.ai minutes.

    Bind to `127.0.0.1`, create an admin account under **Settings → Security**, and
    only then expose it.

This is deliberate — there is no default password to leak and no bootstrap credential
to forget to change — but it puts the first step on you.

## Password storage

```text
salt   = SHA-256(FETCHLY_SECRET_KEY : username : "salt")
pepper = hex(SHA-256(FETCHLY_SECRET_KEY : "pepper"))
hash   = PBKDF2-HMAC-SHA256(password : pepper, salt, 200_000)
```

Only the hash is stored. Verification uses a constant-time comparison on both the
username and the hash.

!!! warning "The secret key is part of the hash"
    Salt and pepper are derived from `FETCHLY_SECRET_KEY`. Rotating the key invalidates
    the stored password — you would have to reset the credentials afterwards. Treat the
    key as permanent for the life of the instance.

## Sessions

| Property | Value |
|---|---|
| Cookie name | `fetchly_session` |
| Signing | HMAC over the payload with `FETCHLY_SECRET_KEY` |
| Flags | `HttpOnly`, `SameSite=Lax`, `Secure` when `FETCHLY_BEHIND_HTTPS=1` or the request is HTTPS |
| Lifetime | Absolute, `session_max_days` (1–7, default 7), counted from login |
| Invalidation | Bumping `session_version` invalidates every existing session at once; logout does this too |

Cookie `Max-Age` matches the remaining lifetime, so the browser drops the cookie at the
same moment the server stops honouring it.

## CSRF

A double-submit cookie protects every `POST`, `PUT`, `PATCH`, and `DELETE` request to
`/login`, `/logout`, and `/api/*`. The client must echo the cookie value in the
`X-CSRF-Token` header or a `csrf_token` form field. A browser request from another origin
is rejected as well. See [API Authentication](../api/authentication.md#csrf).

## Security headers

fetchly sets these headers itself:

| Header | Value |
|---|---|
| `Content-Security-Policy` | Own origin only, plus YouTube thumbnail hosts for images; framing forbidden |
| `X-Frame-Options` | `DENY` |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `strict-origin-when-cross-origin` |
| `Cross-Origin-Opener-Policy`, `Cross-Origin-Resource-Policy` | `same-origin` |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains`, only for HTTPS requests |

A request counts as HTTPS when a proxy listed in `FORWARDED_ALLOW_IPS` sends
`X-Forwarded-Proto: https`. `FETCHLY_BEHIND_HTTPS` has no effect on this header.

!!! warning "HSTS also covers subdomains"
    Once a browser has seen the header, it refuses plain HTTP for that host name and all
    of its subdomains for a year. Check that they all serve HTTPS. To use a different
    policy, override the header in your proxy.

## Anti-bot on login

The public `POST /login` carries an invisible check with no user interaction: a
CSS-hidden honeypot field and an HMAC-signed time-trap token. See
[Anti-Bot Protection](anti-bot.md). It is a bot signal; the login rate limit is what
bounds password guessing.

## Rate limiting

Every route that does work carries a limit, keyed on client IP. The strictest sit on login (5/minute),
settings writes (5/minute), Lalal.ai operations (5/minute), and bulk deletion
(2/minute). See [Rate Limiting](rate-limiting.md).

## GeoIP data

The job detail "requester" tile shows who submitted a job. It resolves IPs with GeoLite2 databases downloaded from a
third-party mirror that publishes no checksum or signature, so the download is validated
by parsing it, not authenticated. The result is display-only and feeds no access
decision. The download connects directly and ignores `HTTPS_PROXY`.

## Secrets handling

| Secret | Storage | Exposure |
|---|---|---|
| `FETCHLY_SECRET_KEY` | Environment | Never rendered or logged |
| Admin password | Database, hashed | Never returned by any endpoint |
| Lalal.ai activation key | Database | Excluded from `GET /api/settings` |
| Platform cookies | `DATA_DIR/cookies/` (dir `0700`), files mode `0600` | Never rendered; a warning is logged if permissions are loose |

## Container hardening

- Application code is copied **root-owned** and normalized to `a+rX`; only `/app/data`
  is writable, so a compromised process cannot rewrite its own modules, templates, or
  the JavaScript served to browsers
- The container runs as `appuser` (UID 1000) from its first process; it never starts as
  root, ships no `gosu`, and the entrypoint changes no ownership
- The shipped Compose file sets `cap_drop: [ALL]` with no capability added back, and
  `no-new-privileges:true`
- No CDN: Bootstrap and wavesurfer.js are vendored, which is what lets the example
  Caddy CSP use `script-src 'self'`

## Reporting a vulnerability

Report privately through [GitHub Security Advisories](https://github.com/Gill-Bates/fetchly/security/advisories)
rather than in a public issue.

## Next

<div class="grid cards" markdown>

-   :material-account-key: **[Authentication](authentication.md)**
-   :material-robot-off: **[Anti-Bot Protection](anti-bot.md)**
-   :material-speedometer: **[Rate Limiting](rate-limiting.md)**
-   :material-check-decagram: **[Best Practices](best-practices.md)**

</div>
