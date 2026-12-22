# Reverse Proxy

fetchly speaks plain HTTP inside the container. Terminate TLS at a proxy and forward to
port `8000`.

## Checklist

| Step | Why |
|---|---|
| Forward to `:8000` | The app's only listener |
| Set `FETCHLY_BEHIND_HTTPS=1` | Marks the session cookie `Secure` |
| Set `FORWARDED_ALLOW_IPS` to the proxy | Makes forwarded scheme and client IP trustworthy |
| Set **Public hostname** in Settings | Share links get a resolvable host |
| Bind the container to loopback | Nobody reaches the app around the proxy |
| Allow SSE to stream | Buffering breaks live job updates |

## Trusted proxies

```yaml
environment:
  FETCHLY_BEHIND_HTTPS: "1"
  FORWARDED_ALLOW_IPS: "172.18.0.0/16"
```

`FORWARDED_ALLOW_IPS` decides whose `X-Forwarded-*` headers are believed. It accepts
comma-separated IPs and CIDRs and defaults to `127.0.0.1,::1`.

!!! danger "`*` is rejected"
    Client IP is what the rate limiter keys on. If any caller's `X-Forwarded-For` were
    trusted, every limit could be bypassed by rotating a header value. fetchly refuses
    to start with a wildcard rather than run in that state — set your proxy's actual
    address or network.

If the value is wrong, every request appears to come from the proxy, so all clients
share one rate-limit bucket and the logs attribute everything to a single address.

## Caddy

An example [`Caddyfile`](https://github.com/Gill-Bates/fetchly/blob/main/Caddyfile)
ships in the repository:

```caddy title="Caddyfile"
# Optional Caddy reverse-proxy example for Fetchly.
# Provided as a starting point for your own deployment.
# Review and adapt all settings before use.
# Administrators are responsible for configuration, security,
# TLS certificates, trusted proxies and ongoing maintenance.
#
# Generic Caddy reverse-proxy template.
# Replace `example.com` with the public hostname for your deployment.
# fetchly sends its own nonce-based Content-Security-Policy and security headers. The `?` defaults
# below fill in a header only when the response lacks it; never set a static CSP here. Set
# FORWARDED_ALLOW_IPS and FETCHLY_BEHIND_HTTPS=1 on fetchly (see docs/configuration/reverse-proxy.md).

example.com {
	# Compression (modern + fallback)
	encode zstd gzip
	# Reverse proxy
	# Replace 127.0.0.1:8000 with the address of the upstream application.
	# If Caddy runs in Docker, use the shared service name/network instead,
	# for example: reverse_proxy fetchly:8000
	reverse_proxy 127.0.0.1:8000 {
		transport http {
			# Below Gunicorn's 2s keep-alive, so Caddy never reuses a connection the app already closed.
			keepalive 1s
		}
	}
	# Add includeSubDomains or preload only as a deliberate decision.
	header {
		Strict-Transport-Security "max-age=31536000"
		Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
		?X-Content-Type-Options nosniff
		?X-Frame-Options DENY
		?Referrer-Policy strict-origin-when-cross-origin
		-Server
		-X-Powered-By
	}
	# Limits request bodies only; the largest upload is a 2 MiB watermark logo.
	request_body {
		max_size 10MB
	}
	# Optional access logging. Configure rotation according to your setup.
	# log {
	#     output file /var/log/caddy/access.log
	# }
}
```

If Caddy runs in Docker on a shared network, use the service name instead:
`reverse_proxy fetchly:8000`.

fetchly itself already sends `Strict-Transport-Security` with `includeSubDomains` for HTTPS
requests, see [Security headers](../security/overview.md#security-headers). For a policy without
subdomains, make sure the proxy replaces that header instead of adding a second one.

!!! note "Do not set a Content-Security-Policy in the proxy"
    fetchly sends its own policy with a per-request nonce for the one stylesheet
    wavesurfer.js builds into the trim view's shadow root. A static `Content-Security-Policy`
    header in the proxy replaces it and either breaks the waveform layout or weakens the
    policy (`'unsafe-inline'`, wider `connect-src`). The app also sets `X-Frame-Options`,
    `X-Content-Type-Options` and `Referrer-Policy`; the example only adds them with the `?`
    prefix, which keeps the app's value and fills in a missing one.

## nginx

```nginx
server {
    listen 443 ssl http2;
    server_name fetchly.example.com;

    ssl_certificate     /etc/letsencrypt/live/fetchly.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/fetchly.example.com/privkey.pem;

    client_max_body_size 10M;

    location / {
        proxy_pass http://127.0.0.1:8000;

        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host  $host;

        # Server-Sent Events: no buffering, no early timeout
        proxy_buffering    off;
        proxy_cache        off;
        proxy_read_timeout 3600s;
        proxy_http_version 1.1;
    }
}
```

!!! warning "`proxy_buffering off` is not optional"
    With buffering on, nginx holds the SSE stream and the dashboard shows nothing until
    a job finishes. The same applies to any proxy that buffers responses by default.

## Traefik

```yaml
labels:
  - "traefik.enable=true"
  - "traefik.http.routers.fetchly.rule=Host(`fetchly.example.com`)"
  - "traefik.http.routers.fetchly.entrypoints=websecure"
  - "traefik.http.routers.fetchly.tls.certresolver=letsencrypt"
  - "traefik.http.services.fetchly.loadbalancer.server.port=8000"
```

Set `FORWARDED_ALLOW_IPS` to the Docker network Traefik reaches fetchly on.

## Share links behind a proxy

Share links are built from the `Host` of the request that created them. Behind a proxy
that does not forward `X-Forwarded-Host`, that is an internal name the recipient cannot
resolve.

**Settings → General → Sharing → Public hostname** — enter a bare hostname or IP (no
scheme, port, or path). HTTPS is assumed when it is set. The **Detect** button fills it
from the current request.

See [Share Links](../features/sharing.md).

## Request size and timeouts
The proxy only has to carry small request bodies: the largest upload is a 2 MiB
watermark logo, so 10 MB is ample. The body limit does not affect downloads, which fetchly
streams to the browser. Do not set a short response timeout, or long transfers and the
SSE stream are cut off mid-way:

| Proxy | Setting |
|---|---|
| Caddy | `request_body { max_size 10MB }`; no response timeout by default |
| nginx | `client_max_body_size`, `proxy_read_timeout` |
| Traefik | `respondingTimeouts.readTimeout` |

## Verifying

```bash
# TLS terminates and the app answers
curl -fsS https://fetchly.example.com/health

# Cookies are marked Secure
curl -s -D - -o /dev/null https://fetchly.example.com/login | grep -i set-cookie

# SSE streams instead of buffering (expect a keep-alive within ~5 s).
# With authentication enabled this needs a session cookie.
curl -N https://fetchly.example.com/events
```
