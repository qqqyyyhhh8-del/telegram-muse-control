#!/usr/bin/env python3
"""On-demand search of the authorized Telegram DM history.

For explicit questions about Telegram history from main chat or the
bound DM. Returns at most 10 matching lines; never exports the whole
history. Usage: history_search.py <query words...>
"""

import json
import os
import sys

STATE = os.environ.get(
    "MUSEAI2BOT_STATE", os.path.expanduser("~/hooks/state/telegram-inbox"))


def main():
    query = " ".join(sys.argv[1:]).strip()
    if not query:
        print(json.dumps({"error": "empty query"}))
        return 2
    matches = []
    try:
        for line in open(os.path.join(STATE, "history.jsonl"), encoding="utf-8"):
            if not line.strip():
                continue
            entry = json.loads(line)
            if query.lower() in (entry.get("text") or "").lower():
                matches.append({"role": entry.get("role"),
                                "text": entry.get("text")})
                if len(matches) >= 10:
                    break
    except OSError:
        pass
    print(json.dumps({"matches": matches}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
