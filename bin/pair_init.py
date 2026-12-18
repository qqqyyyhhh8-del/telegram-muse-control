#!/usr/bin/env python3
"""Pairing initializer. Refuses when already bound, and refuses to
replace a still-valid pending code unless --new is given while
unbound. Prints the pairing link once; stores only the code hash.
Never opens a listener.
"""

import hashlib
import json
import os
import secrets
import sys
import time

STATE = os.environ.get(
    "MUSEAI2BOT_STATE", os.path.expanduser("~/hooks/state/telegram-inbox"))


def main():
    bot = os.environ.get("MUSEAI2BOT_BOT_USERNAME", "")
    if not bot:
        print(json.dumps({"ok": False, "error": "bot username env missing"}))
        return 2
    os.makedirs(STATE, exist_ok=True)
    path = os.path.join(STATE, "pairing.json")
    pairing = {}
    if os.path.exists(path):
        try:
            pairing = json.load(open(path, encoding="utf-8"))
        except ValueError:
            print(json.dumps({"ok": False, "error": "pairing file corrupt"}))
            return 1
    if pairing.get("bound"):
        print(json.dumps({"ok": False, "error": "already bound"}))
        return 1
    if (pairing.get("code_hash") and not pairing.get("used")
            and time.time() < pairing.get("expires_at", 0)
            and "--new" not in sys.argv):
        print(json.dumps({"ok": False, "error": "pending code still valid",
                          "expires_at": pairing["expires_at"]}))
        return 1
    code = secrets.token_urlsafe(24)
    pairing = {
        "code_hash": hashlib.sha256(code.encode()).hexdigest(),
        "expires_at": int(time.time()) + 15 * 60,
        "used": False,
        "bound": None,
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(pairing, fh)
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    print(json.dumps({
        "ok": True,
        "link": f"https://t.me/{bot}?start={code}",
        "expires_at": pairing["expires_at"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
