#!/usr/bin/env bash
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"
if [ "${HATCH_HOOK_DRY_RUN:-0}" = 1 ]; then
  silent "watchdog dry run" '{}'
  exit 0
fi
bin="$HOME/workspace/custom-connectors/custom.telegram/bin"
dir="$HOME/hooks/state/telegram-watchdog"
umask 077
mkdir -p "$dir"
if ! out="$(python3 "$bin/watchdog.py" 2>/dev/null)"; then
  # Python or the monitor itself may be missing. Avoid an alert every five minutes.
  if mkdir "$dir/check-failed" 2>/dev/null; then
    if ! (wake "Telegram watchdog failed" '{"watchdog_failed":true}'); then
      rmdir "$dir/check-failed" || true
      exit 1
    fi
  else
    silent "watchdog still unavailable" '{}'
  fi
  exit 0
fi
rmdir "$dir/check-failed" 2>/dev/null || true
if [[ "$out" == *'"decision": "wake"'* ]]; then
  if ! (wake "Telegram bridge fault" "$out"); then
    python3 "$bin/watchdog.py" retry-batch <<< "$out" >/dev/null
    exit 1
  fi
else
  silent "no new Telegram fault" '{}'
fi
