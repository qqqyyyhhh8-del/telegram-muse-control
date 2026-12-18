#!/usr/bin/env bash
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"
if [ "${HATCH_HOOK_DRY_RUN:-0}" = 1 ]; then
  silent "dry run: no Telegram calls or queue changes" '{}'
  exit 0
fi

# museai2bot: single getUpdates long-poll via poll.py. The poller prints
# only a decision JSON (counts/events/error class, never message text,
# pairing code, ids, or credentials), which is safe to log.
out="$(python3 "$HOME/workspace/custom-connectors/custom.telegram/bin/poll.py" 2>/dev/null)" || out='{"decision":"silent","error":"poller_crash"}'
decision="$(printf '%s' "$out" | jq -r '.decision // "silent"' 2>/dev/null || echo silent)"
log "poll" "$out"
if [ "$decision" = "wake" ]; then
  wake "telegram message queued" "$out"
else
  silent "no bound message" "$out"
fi
