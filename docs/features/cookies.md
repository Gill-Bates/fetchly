# Platform Cookies

Public URLs download signed out. Age-gated, private, and login-walled content needs a
signed-in browser session, imported per platform.

**Settings → Integrations → Cookies**

Platforms can also be switched off entirely under
[Settings → Integrations → Platforms](../configuration/settings.md#platforms).

## Importing a session

The reliable path is a *Copy as cURL* from your browser's dev tools:

1. Open the platform's site in a browser where you are **signed in**
2. Press ++f12++ to open the dev tools
3. Go to the **Network** tab and select the **Fetch/XHR** filter
4. **Reload** the page
5. Right-click a request to that platform that sends a `Cookie` header → **Copy** → **Copy as cURL**
6. Paste it into the platform's tile in fetchly

## Accepted formats

fetchly accepts what the browser dev tools and cookie extensions produce:

| Format | What it is |
|---|---|
| `header` | A bare `name=value; name2=value2` string, with or without a leading `Cookie:` |
| `request` | A whole *Copy as cURL* (bash or cmd) / *Copy as fetch* / *Copy as PowerShell* command. Chrome's `$'...'` bodies, unquoted URLs and `--url` are understood |
| `json` | The array written by cookie-export extensions (Cookie-Editor, EditThisCookie) — the only input carrying real expiry metadata |
| Netscape jar | A prepared `cookies.txt`, via the file upload |

A pasted request must have gone to the platform you paste it into. A request to a
foreign domain (a CDN or analytics call on the same page) is rejected, because its
cookies are not the first-party session. If the target cannot be determined at all, the
paste is rejected with "Could not determine which site this request went to...", and the
URL has to start with `https://`.

| Limit | Value |
|---|---|
| Max input size | 256 KiB |
| Encoding | UTF-8 |
| Rate limit | 10/minute (import, delete) |

## Validity checking

A tile's status says whether the stored cookies can be read, belong to the platform,
have not expired, and include a signed-in session.

| Platform | Expected cookie domains |
|---|---|
| YouTube | `.youtube.com`, `.google.com` |
| TikTok | `.tiktok.com` |
| Instagram | `.instagram.com` |
| Facebook | `.facebook.com` |

!!! info "Never a live check"
    fetchly does not contact the platform to test your cookies. A revoked session still
    shows as valid, and the platform rejects it at download time.

A pasted import without a session cookie is rejected, and the message names the missing
cookie. The file upload also accepts a jar without one, for scripted setups.

The status is read when you open Settings and after an import or removal; reload the
page to refresh it. Every download checks the cookies again.

## What a tile shows

Each tile in **Settings → Integrations → Cookies** carries a status badge, and under it
a line of chips describing what is actually stored.

| Badge | Status | Meaning | Downloads for that platform |
|---|---|---|---|
| None stored | `missing` | No jar imported yet | Run signed out |
| Valid | `valid` | Parses, and holds unexpired cookies for the platform's domains | Use the jar |
| Expired | `expired` | Every cookie for the platform's domains is past its expiry | Run signed out |
| Invalid | `invalid` | Not a Netscape jar, empty, or holds no cookies for this platform's domains | Run signed out |

The chips under a stored jar:

| Chip | Meaning |
|---|---|
| `12 cookies for .youtube.com, .google.com` | How many cookies the file holds, and which of the platform's domains they cover. Worth reading: a jar copied from the wrong request is otherwise indistinguishable from a working one |
| `expires 14 Mar 2027, 193 days left` | The **earliest** expiry among the platform's unexpired cookies — not a promise the session is still alive |
| `no expiry date` | The import came from a copied request header, which carries no expiry dates at all. Only a cookie-extension JSON export does |
| `updated 2 hours ago` | The file's last modification time. yt-dlp rewrites the jar at the end of every run, so it moves when a download ran. It is not proof that the login still works |
| `Missing sessionid - downloads run signed out` | Structurally fine, but the cookie that marks a signed-in session is gone. The downloader looks for these by name |
| `Expired on 14 Mar 2026 - downloads run signed out` | Shown in place of the chips above once everything has expired |

Each tile's actions: **Paste cookies** opens the guided import dialog (it stays open on
a rejected paste, so the text is never lost), and **Remove**, shown only while a jar
exists, deletes it.

## How cookies are used

The platform is detected from the submitted URL, and the matching jar — if any — is
passed to yt-dlp for that job. A jar that is missing, unparseable, or whose session
cookies have all expired is **skipped**, and the download runs signed out rather than
failing.

Signed out is a working state, not an error: public URLs download exactly as they
always did. Only content the platform actually gates behind a login fails, and the
resulting message says whether to add cookies or refresh expired ones. So there is no
need to keep a jar current for a platform whose content you only pull publicly, and a
jar going stale never breaks a queue mid-run.

## Deleting

Each tile has a **Remove** action. Deleting a jar reverts
that platform to signed-out downloads.

## Security

!!! danger "A cookie jar is a live session"
    An imported jar is a working, signed-in session for your own account on that
    platform. Anyone who reads the file can act as you there.

- Files are stored under `DATA_DIR/cookies/` at mode `0600`
- fetchly logs a warning if a jar is found group- or world-readable
- Treat the whole data volume as a credentials store: restrictive permissions,
  encrypted backups, no casual sharing of snapshots
- Sign out of the platform in the browser you copied from, and it invalidates the
  imported session too — copy from a session you intend to keep alive

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Import rejected: request went to another domain | A request to a CDN or analytics host was copied; pick one whose domain is the platform's |
| Import rejected: "Could not determine which site this request went to" | The pasted request has no recognizable `https://` URL |
| Tile says no session cookie | The copied request was not from a signed-in page, or the wrong request was copied |
| Tile is valid but downloads are still gated | The platform revoked the session; re-import |
| Import rejected as too large | Something other than a cookie header or export was pasted |
| Import rejected as not UTF-8 | A binary file was uploaded |

More in [Troubleshooting](../troubleshooting.md).
