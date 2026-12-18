# museai2bot recovery and rollback

## Persistence

Everything durable lives under HOME: connector source in
`~/workspace/custom-connectors/custom.telegram/`, state in
`~/hooks/state/telegram-inbox/`, hook definition in
`~/hooks/definitions/telegram-inbox.json`, shared notes in
`~/workspace/museai2bot/shared-notes.md`. Recovery relies on the platform
preserving HOME. Keep private backups of important state. The bot token lives only
in Muse Secure Vault via the `custom.telegram` connection.

## v2.4 upgrades

Follow [DEPLOY.md](../DEPLOY.md) to update all three hooks. Check
`python3 ~/workspace/custom-connectors/custom.telegram/bin/watchdog.py --dry-run`
after the inbox hook has polled. Keep `telegram-watchdog/incidents.json` in
`~/hooks/state/`, and `groups.json` and `groups/` in the inbox state directory.
For rollback, pause the three hooks and restore the previous scripts and Hook
registrations from the pre-upgrade backup. Preserve live state and offset.
Never enable two Telegram consumers at once.

## Startup self-check

Run any time, idempotent:

```text
python3 ~/workspace/custom-connectors/custom.telegram/bin/selfcheck.py
```

It verifies pairing/offset/settings parse, helper compilation, hook
definition and enabled flag, recovers a stale `processing.jsonl`
(older than 10 minutes) back into the inbox deduped by update_id and
against history, cleans media older than 7 days, and prints counts
only. A second run is a no-op. It works under a temporary HOME for
drills because all paths derive from `~`.

## Failure modes

- 409 Conflict in hook log: another getUpdates consumer exists.
  Find and stop it; the poller flock prevents self-overlap.
- Worker died mid-reply: claimed.jsonl remains. Recovery requeues
  stale claims after 10 minutes. History
  update_ids prevent duplicate replies.
- Hook disabled or definition lost: re-add from
  `hooks/telegram-inbox.json` in the source zip (script + prompt),
  dry-run, then enable. State and binding are untouched.
- Credential rejected (401/404): confirm surrogate is spliced raw,
  then reconnect via secure entry with the registered details in
  CONNECTOR.md (`reconnect: true`) only if a carried request was
  still rejected.

## Rollback to v1

A v1 backup (source, connector doc, hook definition and script) is
kept at `~/workspace/museai2bot/backup-v1/` on the live machine.

1. Copy `backup-v1/bin/telegram.py` and `backup-v1/bin/poll.py` over
   the connector bin files; copy `backup-v1/CONNECTOR.md` back.
2. Restore the worker prompt from `backup-v1/hooks/telegram-inbox.json`
   with the hooks update tool (enabled state is preserved).
3. Run selfcheck and one hook dry-run; confirm silent with no error.
4. State, binding, offset, queue and history are shared between
   versions and are not rolled back. v2-only files (settings.json,
   latency.jsonl, media/, artifacts/) are harmless leftovers.

## v2.1 recovery

Recovery is automatic: every poll runs queue recovery inside
poll.lock before getUpdates, and selfcheck runs the same path.
Stale claims (lease over 10 minutes) and failed-due claims return
to the inbox deduped; completed update_ids in done.jsonl/history
are never resent; corrupt lines are preserved in quarantine.jsonl.
Rollback to v2: restore bin/ and hook prompt from backup-v2 the
same way as v1 rollback; queue files claimed/done/quarantine are
additive and harmless to older code.

## Transcription recovery

If transcribe.py returns engine_missing or model_missing, voice-in
falls back to caption/text and says so. To enable real transcription
later, run `docs/setup_transcribe.sh --yes` (isolated venv + model
in HOME), then set `MUSEAI2BOT_TRANSCRIBE_VENV` if needed and verify
with a synthetic voice file. Removing the venv/model returns to the
fallback; no other state changes.
