# Anti-Bot Protection

The login form carries an invisible check against bots. You do not have to solve
anything, and no third-party service is involved.

## "We couldn't verify your submission"

Reload the login page and sign in again. The message appears when:

- the page was open for more than **6 hours**
- the form was sent less than **1 second** after the page loaded
- `FETCHLY_SECRET_KEY` changed while the page was open
- an extension or password manager filled a hidden field

## Scripts

A script has to load `/login` first, wait, and send the token from the page. See
[API Authentication](../api/authentication.md).

The check stops simple automation. Password guessing is limited by the login
[rate limit](rate-limiting.md), so use a long, unique admin password.
