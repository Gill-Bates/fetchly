# Stem Separation

fetchly can split a finished audio job into vocals (**A Cappella**) and
**Instrumental** using
[Lalal.ai](https://www.lalal.ai/). The integration is optional and off until you enter
an activation key.

<p align="center">
  <a href="https://www.lalal.ai/"><img src="../assets/img/lalal_ai.svg" alt="Lalal.ai" width="130"></a>
</p>

## Connecting your account

1. Open **Settings → Integrations → Lalal.ai** and choose **Click to Connect**.
2. Enter your Lalal.ai **activation key**. fetchly checks it with Lalal.ai and shows the
   status.

Only a key that Lalal.ai rejects is marked invalid. If Lalal.ai is busy, down, or does
not answer in time, your key stays as it is; try again later. Activation is limited to
5 attempts per minute.

!!! danger "The key is a billing credential"
    The key is stored on your data volume. Anyone with access to the volume can read it,
    and anyone who can use your fetchly instance can spend your Lalal.ai minutes. Enable
    [authentication](../security/authentication.md) before exposing the instance.

**Disconnect** removes the key and the stored account details.

## Remaining minutes

The Lalal.ai tile shows the connected account and its remaining processing time, for
example `Logged in as you@example.com - 261m 30s`. It is updated after you connect and
after a split, and can be up to 5 minutes old. No number means the balance is unknown;
`0m 00s` means it is used up.

## Splitting a track

On a finished **audio** job, open the arrow next to **Download** and choose
**Instrumental** or **A Cappella**. The result downloads when it is ready.

Lalal.ai always produces both parts, and fetchly keeps both. Choosing the other part
later, or the same one again, uses no further minutes. A failed split leaves no files.

To split only a section, select it in the [trim dialog](trimming.md) and use the same
two buttons there.

## Limits

| Limit | Value |
|---|---|
| Maximum track length | 10 minutes |
| **Limit long tracks** | On by default |
| Splits running at once | 2 for the whole server |
| Split requests | 5 per minute |
| Result file size | 4 GiB by default, 1–100 GiB (**Lalal result limit (GiB)**) |

With **Limit long tracks** on, full tracks over 10 minutes, or of unknown length, are
blocked before anything is sent. Turning it off lets the request through; Lalal.ai may
then reject it or process only part of it, at your cost. Trimming first is the reliable
way.

## When it does not work

| What you see | What to do |
|---|---|
| Buttons are greyed out, "Lalal.ai is not connected" | Connect your account |
| Buttons are greyed out, blocked by Duration Guard | Trim the track first |
| "already in progress" | The same split is running; wait for it |
| Server busy | Two splits are running; try again after a few seconds |
| Lalal.ai unavailable or timed out | Try again later; your key stays valid |
| Status shows a key error | Reconnect with a valid key |
