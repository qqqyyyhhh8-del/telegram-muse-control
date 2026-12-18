# museai2bot v2

Telegram private-chat bridge to Muse, running inside Muse's own cloud
Linux VM. One bound owner, one bot, one getUpdates long-poller.

## Architecture

- `custom.telegram` connector: bot token held only in Muse Secure
  Vault, registered for `api.telegram.org` only, placement
  `url_path_segment:/bot{}`. Helpers fetch an `hsurr:` surrogate at
  runtime and splice it raw into the URL path; the proxy swaps in the
  real token on approved egress. Percent-encoding the surrogate breaks
  the swap (Telegram 404).
- `telegram-inbox` event hook (30s interval): Bash wrapper calls
  `bin/poll.py`, which long-polls getUpdates for 25s under a flock so
  there is exactly one consumer. Idle polls stay silent and cost no
  model turn. Queued messages wake a worker agent.
- Pairing: unbound bot accepts only `/start <one-time code>` in a
  private chat. Code is 192-bit random, stored as SHA-256 hash,
  15-minute expiry, single use. Success locks from.id + chat.id;
  later messages cannot rebind. Groups and strangers are ignored.
- State in `~/hooks/state/telegram-inbox`: `offset`, `pairing.json`,
  `inbox.jsonl` (queue persisted before offset advances, deduped by
  update_id), `history.jsonl` (last 40 lines), `settings.json`,
  `latency.jsonl`, `media/<update_id>/`, `artifacts/`.

## v2 features

- Media in: photo/document/audio/voice + caption queued with file
  descriptor; worker downloads via helper `download` (getFile, 20MB
  cap, dest restricted to state/media, basename sanitized, never
  executed), views images natively, reads documents/PDF/tables with
  tools, transcribes audio with the transcribe skill when available.
- Media out: real multipart `send-photo`, `send-document`,
  `send-voice`, `send-audio`; paths restricted to artifacts/ and
  media/. Ask in natural language to generate an image or file; the
  worker saves it to artifacts/ and sends it back.
- Streaming: typing action sent by the poller on enqueue; worker
  sends a placeholder and edits it incrementally as real progress or
  content arrives, final edit commits once. `sendMessageDraft` is
  supported by the helper and verified live; edit is the fallback.
  Long text splits at 3500 chars. HTTP 429 retries with retry_after
  backoff. Dedupe by update_id in history.
- Voice: `/voice on|off` toggles voice replies (settings.json).
  Synthesis via the spoken-audio skill, converted to OGG/Opus with
  ffmpeg, sent with send-voice; text always sent as fallback and
  failures are stated plainly. No local ASR/TTS engine is installed
  in the VM; native skills are the engine.
- Memory bridge: worker searches main-chat memory
  (`muse.memory_search`) and reads/appends
  `~/workspace/museai2bot/shared-notes.md` for durable facts.
  Bidirectional, no bulk export of private chat.
- Tools: bound owner may ask for native Agent tools and skills;
  normal approval boundaries for sensitive actions stay in force;
  no third-party messaging, no credential exposure.
- Commands: `/help`, `/status` (queue, history, voice flag, last
  latency segment), `/voice on|off`, answered deterministically by
  the poller. Latency segments recorded in latency.jsonl
  (queued_at from poller, sent_at from worker).

## Files

- `connector/connector.yaml`, `connector/CONNECTOR.md`
- `bin/telegram.py` helper, `bin/poll.py` poller, `bin/selfcheck.py`
- `hooks/telegram-inbox.json` hook definition incl. worker prompt
- `hooks/telegram-inbox.sh` hook wrapper script
- `tests/test_offline.py` offline regression (16 tests)
- `docs/RECOVERY.md` self-check, recovery, rollback

## Verified

Pairing, confirmation, two real DM rounds (wake, reply, cross-worker
memory), typing, placeholder+edit, sendMessageDraft, synthetic
sendPhoto/sendDocument/sendVoice loopback with getFile download back
(document/voice byte-identical; photo recompressed by Telegram).
Inbound media path is synthetic-tested; live inbound media awaits the
owner sending some.

## Limits

- Bot API download cap 20MB; oversize media refused with a notice.
- Worker reply latency includes model turn time; poll interval adds
  up to ~30s worst case before wake.
- Voice quality depends on native skills; no local engine fallback.
