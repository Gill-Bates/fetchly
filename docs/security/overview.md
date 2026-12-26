# Security Overview

fetchly is built to be exposed to a network you do not fully control — but only after
you have turned authentication on.

## What to know first

- There is **one admin account** and no roles. Whoever is signed in sees every job.
- The data volume holds usable platform sessions and your Lalal.ai key; protect it.
- fetchly speaks plain HTTP. Terminate TLS in a [reverse proxy](../configuration/reverse-proxy.md).

## Built-in protections

| Protection | Effect for you |
|---|---|
| [Login](authentication.md) | Optional; off until you create the account |
| Session lifetime | Signs you out after 1–7 days (default 7) |
| CSRF protection | Scripts must send a token, see [API Authentication](../api/authentication.md#csrf) |
| [Anti-bot check](anti-bot.md) | Invisible check on the login form |
| [Rate limits](rate-limiting.md) | Per client IP, including 5 login attempts per minute |
| [Share links](../features/sharing.md) | Unguessable, with optional use limits |
| Container | Runs as an unprivileged user; only `/app/data` is writable |

## The fresh-install state

!!! danger "A new instance is unauthenticated"
    Authentication is **off** on first start and there is no built-in account. Anyone
    who can reach the port can queue downloads, read every finished file, import
    cookies, and spend your Lalal.ai minutes.

    Bind to `127.0.0.1`, create an admin account under **Settings → Security**, and
    only then expose it.

This is deliberate — there is no default password to leak and no bootstrap credential
to forget to change — but it puts the first step on you.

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

## GeoIP data

The job detail "requester" tile shows who submitted a job. It resolves IPs with GeoLite2
databases downloaded from a third-party mirror that publishes no checksum or signature,
so their origin cannot be verified. The result is for display only and controls no
access. The download connects directly and ignores `HTTPS_PROXY`.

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
