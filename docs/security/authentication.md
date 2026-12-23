# Authentication

fetchly has a single admin identity. Authentication is optional, off by default, and
enabled by creating the account.

## Enabling it

**Settings → Security**

1. Enter an **admin username**
2. Enter a **password** twice
3. Save

| Field | Rules |
|---|---|
| Username | Letters, hyphens, and underscores only; at most 64 characters |
| Password | 8–1024 characters; never trimmed, so leading and trailing spaces count |

Username and password are always changed together: to rename the account, enter the
password again. The **Enable authentication** toggle becomes available once both are
stored.

!!! info "No environment variable, no bootstrap password"
    Credentials exist only in the database. Nothing in the environment can set,
    override, or recover them.

!!! warning "Keep `FETCHLY_SECRET_KEY`"
    The stored password depends on the key. After changing it you cannot sign in until
    you [reset the credentials](#recovering-a-lost-password).

## Signing in and out

Sign-in is limited to 5 attempts per minute per client. A session lasts for
**Settings → Security → Session lifetime** (1–7 days, default 7), counted from sign-in;
activity does not extend it.

Every session ends at once when you sign out, change the credentials, or switch
authentication off or on.

## What needs a sign-in

With authentication **off**, everything is open. With it on, everything requires a
sign-in except:

| Route | Why |
|---|---|
| `GET /health` | Orchestrator health probes |
| `GET /login`, `POST /login` | The login itself |
| `GET /share/{token}` | Share links are meant for people without accounts |
| `GET /static/*`, `GET /favicon.ico`, `GET /flags/{code}.svg` | Assets without user data |

## API access

There is no API token or bearer scheme. Automation uses the same session cookie a
browser gets — see [API Authentication](../api/authentication.md).

## Recovering a lost password

There is no reset flow. With shell access to the data volume, clear the flag directly:

```bash
docker compose stop
sqlite3 data/jobs.db "UPDATE settings SET value='false' WHERE key='enable_authentication';"
docker compose start
```

The instance is then unauthenticated. Set new credentials immediately under
**Settings → Security**, and do this only while the port is not publicly reachable.
