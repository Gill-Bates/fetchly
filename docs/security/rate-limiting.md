# Rate Limiting

fetchly limits how often each client may call a route, counted per client IP (IPv6: per
/64 network). The dashboard (`GET /`), the settings page (`GET /settings`), static
assets, and `GET /health` have no limit.

## Client identification

The limiter keys on the client IP, taken from `X-Forwarded-For` **only** when the
request arrives from an address listed in `FORWARDED_ALLOW_IPS`.

!!! danger "A wildcard is rejected at startup"
    If any caller's forwarded headers were trusted, every limit could be bypassed by
    rotating a header value. `FORWARDED_ALLOW_IPS=*` is refused rather than accepted —
    set your proxy's address or CIDR. The default is `127.0.0.1,::1`.

Limits apply per client and route, never per account: there is no account lockout, so
nobody can lock the administrator out with failed logins.

!!! warning "Shared addresses share a budget"
    Clients behind the same NAT appear as one address. Behind a reverse proxy,
    `FORWARDED_ALLOW_IPS` must contain the proxy, and the proxy must send
    `X-Forwarded-For` (or `X-Real-IP`). Otherwise all users share one budget and one busy
    client throttles everybody. See [Reverse Proxy](../configuration/reverse-proxy.md).

## Limits by route

### Authentication

| Route          | Limit        |
| -------------- | ------------ |
| `GET /login`   | 20/minute    |
| `POST /login`  | **5/minute** |
| `POST /logout` | 20/minute    |

A botnet spread over many networks is limited only by your password strength.

### Jobs

| Route                        | Limit        |
| ---------------------------- | ------------ |
| `POST /api/submit`           | 10/minute    |
| `GET /api/jobs`              | 60/minute    |
| `GET /api/jobs/{id}`         | 60/minute    |
| `POST /api/jobs/{id}/cancel` | 30/minute    |
| `POST /api/jobs/{id}/retry`  | 10/minute    |
| `POST /api/jobs/remove-all`  | **2/minute** |

### Media

| Route                            | Limit      |
| -------------------------------- | ---------- |
| `GET /job/{id}`                  | 120/minute |
| `GET /download/{id}`             | 30/minute  |
| `GET /audio-source/{id}`         | 60/minute  |
| `GET /thumbnail/{id}`            | 120/minute |
| `GET /api/thumbnail-cache/{key}` | 120/minute |
| `GET /api/thumbnail/resolve`     | 30/minute  |
| `GET /api/thumbnail-proxy`       | 30/minute  |

### Settings and system

| Route                                    | Limit        |
| ---------------------------------------- | ------------ |
| `GET /api/settings`                      | 60/minute    |
| `POST /api/settings`                     | **5/minute** |
| `GET /api/settings/watermark-logo`       | 60/minute    |
| `GET /api/settings/watermark-logo/image` | 60/minute    |
| `POST /api/settings/watermark-logo`      | 10/minute    |
| `DELETE /api/settings/watermark-logo`    | 10/minute    |
| `GET /api/stats`                         | 30/minute    |
| `POST /api/stats/reset`                  | 5/minute     |
| `GET /api/stats/bpm-clusters`            | 30/minute    |
| `GET /api/updates`                       | 30/minute    |
| `GET /api/system/host`                   | 60/minute    |
| `GET /api/info`                          | 20/minute    |
| `POST /api/speedtest/run`                | 5/minute     |

### Events

| Route                       | Limit     |
| --------------------------- | --------- |
| `GET /events`               | 30/minute |
| `GET /api/jobs/{id}/events` | 30/minute |
| `GET /api/speedtest/events` | 30/minute |

Independently of the rate limit, at most **200** concurrent SSE connections are
accepted; further connections get `503`. Each client has a 32-event queue. When it is
full, older events are dropped and the client receives a `resync_required` event, after
which it should re-read the job state.

### Cookies

| Route                                | Limit     |
| ------------------------------------ | --------- |
| `GET /api/cookies`                   | 30/minute |
| `POST /api/cookies/{platform}`       | 10/minute |
| `POST /api/cookies/{platform}/paste` | 10/minute |
| `DELETE /api/cookies/{platform}`     | 10/minute |

### Trimming

| Route                                   | Limit     |
| --------------------------------------- | --------- |
| `POST /api/trim/{id}`                   | 10/minute |
| `DELETE /api/trim/{id}`                 | 30/minute |
| `GET /api/trim/{id}/{trim_id}/download` | 30/minute |

### Lalal.ai

| Route                                 | Limit        |
| ------------------------------------- | ------------ |
| `GET /api/lalal/status`               | 30/minute    |
| `POST /api/lalal/auth/activation-key` | **5/minute** |
| `POST /api/lalal/auth/logout`         | 10/minute    |
| `POST /api/lalal/{job_id}`            | **5/minute** |
| `GET /api/lalal/download/{job_id}`    | 10/minute    |

### Share links

| Route                      | Limit     |
| -------------------------- | --------- |
| `POST /api/share/{job_id}` | 20/minute |
| `GET /share/{token}`       | 20/minute |

## Exceeding a limit

The response is `429 Too Many Requests` with the body `{"detail": "Rate limit exceeded"}`
and a `Retry-After` header giving the seconds (at least 1) until a request is admitted
again. The UI surfaces it as a toast; API clients should wait that long before retrying.

The limit counts admitted requests of the last minute, so backing off is enough to
recover. The limits are not configurable.

Rate limits do not bound CPU or memory use; see
[Resources & Workers](../configuration/resources.md).
