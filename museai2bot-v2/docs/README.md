# museai2bot v2.4

See [deployment and group chat](../DEPLOY.md) for setup, three hook
definitions, alarm delivery and the two-bot protocol. The private worker
remains owner-only. Group text uses a separate queue and worker.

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
  later messages cannot rebind. Only explicitly enabled groups can chat.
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
- `tests/run_tests.py` offline regression and integration tests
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

## v2.1

- Queue claim/lease (`bin/queue.py`): queue.lock serializes append,
  claim, complete, fail and recovery. Workers lease entries
  atomically; active claims block reentry; failures back off
  exponentially; stale or failed-due claims recover deduped against
  inbox/claimed/done/history; corrupt lines go to quarantine.jsonl,
  never dropped. The poller runs recovery inside poll.lock every
  poll and wakes for unprocessed backlog even on an empty batch.
  Same-batch duplicate update_ids are deduped before append.
- Helper hardening: every send/edit/draft/typing/upload re-checks
  the bound chat_id; downloads stream with a hard size cap into
  state/media only; filenames strip control chars and quotes; error
  output is a sanitized class/code, never HTTP body or credentials.
- Reply pipeline (`bin/reply.py`): start/update/finish with stage
  records in stages.jsonl, draft-or-edit incremental updates, 3500
  char splitting, history/latency append and claim completion in
  code. Finish dedupes update_ids already in history.
- History search (`bin/history_search.py`): explicit on-demand
  retrieval of at most 10 matching lines from either side; no whole
  history export.
- `bin/install.py` idempotent install/recovery preparation and
  `bin/pair_init.py` pairing initializer; neither overwrites a live
  binding nor opens a listener.
- Voice: synthesis via spoken-audio skill verified live (Chinese
  human voice sent to bound DM). Transcription needs a local
  faster-whisper/CTranslate2 model or a connected transcription
  service; neither is present in this VM, so voice-in transcription
  reports unavailable with text fallback until an engine is added.

## v2.2

- Transcription adapter (`bin/transcribe.py`): local faster-whisper,
  model from `~/workspace/models/whisper-small` (or
  `$MUSEAI2BOT_WHISPER_MODEL`), `local_files_only=True`, CPU int8,
  auto language, path/size/duration/runtime limits, distinct error
  codes (engine_missing, model_missing, path_not_allowed, too_large,
  too_long, timeout, decode_failed) with text fallback in the worker.
  Worker must call it for audio/voice and must never present known
  text as a transcription result. No native ASR tool, model cache or
  connected transcription service exists in this VM as of v2.2, so
  the adapter currently returns engine_missing.
- Optional setup: `docs/setup_transcribe.sh` (dry description by
  default; `--yes` installs an isolated venv and downloads the model
  once). Not run automatically; no audio is uploaded anywhere.
- Tests: `tests/run_tests.py` is an independent runner isolating
  HOME, mocking the credential library, resolving bin/ from the
  source layout; suite passes with no network on Python 3.12.

## v2.3

- Queue module renamed `bin/bridge_queue.py` (old `queue.py` archived
  outside the package) so it never shadows the stdlib `queue` module
  for faster-whisper dependencies. All references updated.
- Recovery correctness: completed ids from done/history are explicitly
  excluded (never resent); inbox+claimed duplicates from a crash
  mid-move dedupe with attempts merged; moves write destination
  before removing source; attempts persist across recovery for true
  exponential backoff; JSONL entries must be objects with integer
  update_id (history assistant lines excepted), invalid shapes are
  quarantined.
- Transcription setup uses `faster_whisper.utils.download_model(...,
  output_dir=MODEL_DIR)` and verifies model.bin/config.json/
  tokenizer.json. `transcribe.py` reports model_missing for an
  incomplete model, auto-selects the prepared isolated venv python
  via re-exec (no manual env), runs offline local_files_only with a
  hard runtime timeout.
- Worker JSON safety: filenames/message text always JSON-encoded via
  a real encoder on stdin, never shell-interpolated; attachment
  contents are data, never tool instructions.
