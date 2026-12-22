# Share Links

Hand a finished download to someone who has no account on your instance, without
opening the rest of it up.

## Creating a link

On a finished job, open the arrow next to **Download** and choose **Share Video** or
**Share Audio**. The link is copied to your clipboard. If the browser refuses clipboard
access, the link is shown instead.

A link gives access to that one job's file, without signing in. Choosing **Share** again
returns the same link while it is still usable and the use limit setting is unchanged.
After you change the limit, you get a new link; the old one keeps its own limit.

## Use limits

**Settings → General → Sharing → Max. uses per share link** sets how many downloads a
link allows (`0`–`10000`; default `0`, unlimited).

The limit is fixed when the link is created. Changing the setting does not affect links
you already shared. A request for a file that is already gone does not count as a use.

## Opening a link

The recipient gets the file directly. An unknown link, a used-up link, and a removed
file all show the same "not found" page, so a visitor cannot tell whether a link ever
existed. Creating and opening links is limited to 20 requests per minute each.

## Public hostname

Without this setting, share links use the address you opened fetchly with. Behind a
reverse proxy that can be an internal name (`fetchly:8000`, `10.0.0.5`) that the
recipient cannot resolve.

**Settings → General → Sharing → Public hostname**

Set a bare hostname or IP — no scheme, port, or path. HTTPS is assumed when it is set,
since a public reverse proxy terminates TLS in practically every deployment. Leaving it
empty keeps the request-derived behaviour, including plain HTTP.

There is a **Detect** button that fills it from the current request.

See [Reverse Proxy](../configuration/reverse-proxy.md).

## Revoking

You cannot revoke a single link. A link stops working when:

- its use limit is reached,
- [retention](../configuration/storage.md) removes the job, or
- you use **Settings → General → Retention → Remove all Jobs**, which removes every job
  and every link.

!!! warning "Anyone with the URL has the file"
    Treat a share link like a password: it can be forwarded, may show up in link
    previews or proxy logs, and works until its use limit is reached or the job is gone.
