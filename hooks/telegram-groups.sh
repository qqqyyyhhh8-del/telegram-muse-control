#!/usr/bin/env bash
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"
if [ "${HATCH_HOOK_DRY_RUN:-0}" = 1 ]; then
  silent "group dry run" '{}'
  exit 0
fi
out="$(python3 "$HOME/workspace/custom-connectors/custom.telegram/bin/group_chat.py" tick)"
if [[ "$out" == *'"decision": "wake"'* ]]; then
  wake "Telegram public text waiting" '{}'
else
  silent "no public text waiting" '{}'
fi
