# Telegram

- `custom.telegram` connects Muse to the Telegram Bot API at `api.telegram.org`. It authenticates with the registered `api_key` credential, which is the bot token the user entered through secure entry.

- The helper is `~/workspace/custom-connectors/custom.telegram/bin/telegram.py`. Commands: `getme`, `webhook-info` (sanitized, never prints the URL), `updates --offset N --timeout S`, `send`, `edit`, `draft`, `typing`, `download` (getFile plus safe download under state/media), and multipart `send-photo`, `send-document`, `send-voice`, `send-audio` (paths restricted to state/artifacts and state/media). All calls retry HTTP 429 with retry_after backoff.

- `telegram-inbox` is the single Telegram poller (30s). Only the bound owner has private tool, memory, media and pairing access. State lives in `~/hooks/state/telegram-inbox`. Never start a competing poller. `telegram-groups` (30s) handles opted-in group text through `group_chat.py` only. Never provide group workers with private context, files or owner tools. `telegram-watchdog` (300s) checks local state and sends incident notices to the Muse main chat. See DEPLOY.md in the source package.

## Connect

- The connection was registered with `credentials.request_api_access` and these details. Reuse them to reconnect:

```json
{
  "provider": "telegram",
  "auth_scheme": "api_key",
  "placement": "url_path_segment:/bot{}",
  "api_hosts": ["api.telegram.org"]
}
```

- Before the first change in a conversation, prove access with a harmless read:

```text
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py getme
```

## Credentials

- The registered connection holds the credential. Helpers import `/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py`, which returns an `hsurr:` surrogate and places it where the provider reads the key. Muse swaps in the real credential only on an approved request to a registered host.

- Splice the surrogate into the URL path exactly as returned, without URL-encoding it. Verified on 2026-12-19: the percent-encoded form from `url_with_surrogate_path_segment` reached Telegram unswapped and returned HTTP 404, while the raw splice `https://api.telegram.org/bot<surrogate>/getMe` swapped correctly and returned ok.

- Never put a key, token, password or cookie in this doc, a helper, a command argument, an environment variable or a log. Never ask the user to paste one in chat.

- Keep redirects disabled on authenticated requests.

- The first requests to `api.telegram.org` from an agent turn required user approval. After two approvals, a further request in the same conversation went through with no approval card. Whether that approval persists across conversations or restarts is unverified.

- On a 401 or 403, check the request first. Confirm that the helper attached the credential, that the host is registered and that the placement and scopes match.

- Only when a request that carried the credential is still rejected, call `credentials.request_api_access` with the details above and `"reconnect": true`.

## Verify bot identity

- Run `getme` to confirm the token works and read the bot identity. It is read-only and sends nothing.

```text
python3 ~/workspace/custom-connectors/custom.telegram/bin/telegram.py getme
```

- Read `result.id`, `result.username`, and `result.can_read_all_group_messages` from the JSON it prints. A false `can_read_all_group_messages` means group privacy mode is on, which the user can change in BotFather with `/setprivacy`.

## Recover from errors

- HTTP 404 with a Telegram JSON body means Telegram saw an invalid token in the path. Check that the surrogate was spliced raw and unencoded before suspecting the stored token.

- A timeout during the proxy tunnel on the first request can mean the approval card waited longer than the socket timeout. Retry once after approval.

- After a failed or timed-out change, check the current state with a read before trying again, because the first request may have completed.

## Limits

- Verified live on 2026-12-19: pairing, confirmation send, two real DM rounds with wake and reply, typing, placeholder send plus edit, sendMessageDraft, and synthetic loopback sendPhoto/sendDocument/sendVoice to the bound chat with getFile download back (document and voice byte-identical, photo recompressed by Telegram). Offline regression `~/workspace/museai2bot/tests/test_offline.py` passes 16/16. Inbound media handling is synthetic-tested; live inbound media awaits the user sending some. No local ASR or TTS engine is installed; the worker uses native transcription and spoken-audio skills when available, with text fallback.

- Hook context verified on 2026-12-19: the disabled-by-default test hook `telegram-getme-test` ran the getMe helper unattended every 60 seconds for six live polls, each finishing in about 0.8 seconds with no approval card and no per-request approval. Whether that holds across a VM rebuild or over longer periods is unverified.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
