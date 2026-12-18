#!/usr/bin/env python3
"""museai2bot startup self-check and idempotent recovery.

Safe to run repeatedly. Verifies state files, recovers a stale
processing queue back into the inbox (deduped by update_id), cleans
old media, and reports JSON without ids, text, or credentials.
Works under a temporary HOME for drills: all paths derive from ~.
"""

import json
import os
import py_compile
import sys
import time

HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, "hooks/state/telegram-inbox")
HOOK_DEF = os.path.join(HOME, "hooks/definitions/telegram-inbox.json")
BIN = os.path.dirname(os.path.abspath(__file__))


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def read_jsonl(path):
    out = []
    try:
        for line in open(path, encoding="utf-8"):
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def main():
    report = {"ok": True, "checks": {}, "recovered": 0, "cleaned_media": 0}
    os.makedirs(STATE, exist_ok=True)
    for sub in ("media", "artifacts"):
        os.makedirs(os.path.join(STATE, sub), exist_ok=True)

    pairing = load_json(os.path.join(STATE, "pairing.json"), None)
    report["checks"]["pairing_parse"] = pairing is not None
    report["checks"]["bound"] = bool(pairing and pairing.get("bound"))
    try:
        int(open(os.path.join(STATE, "offset")).read().strip())
        report["checks"]["offset_int"] = True
    except (OSError, ValueError):
        report["checks"]["offset_int"] = False
    report["checks"]["settings_parse"] = load_json(
        os.path.join(STATE, "settings.json"), {"voice": False}) is not None

    for name in ("telegram.py", "poll.py"):
        try:
            py_compile.compile(os.path.join(BIN, name), doraise=True)
            report["checks"][f"compile_{name}"] = True
        except Exception:
            report["checks"][f"compile_{name}"] = False
            report["ok"] = False

    hook = load_json(HOOK_DEF, None)
    report["checks"]["hook_definition"] = hook is not None
    report["checks"]["hook_enabled"] = bool(hook and hook.get("enabled"))

    # stale claim recovery via queue module (deduped, quarantine-safe);
    # legacy processing.jsonl from v2 is migrated the same way
    sys.path.insert(0, BIN)
    import bridge_queue as q
    inbox = os.path.join(STATE, "inbox.jsonl")
    legacy = os.path.join(STATE, "processing.jsonl")
    if os.path.exists(legacy) and time.time() - os.path.getmtime(legacy) > 600:
        entries, corrupt = [], []
        for line in open(legacy, encoding="utf-8"):
            if line.strip():
                try:
                    entries.append(json.loads(line))
                except ValueError:
                    corrupt.append(line.rstrip("\n"))
        report["recovered"] += q.append_inbox(STATE, entries)
        if corrupt:
            with open(os.path.join(STATE, "quarantine.jsonl"), "a",
                      encoding="utf-8") as fh:
                for raw in corrupt:
                    fh.write(json.dumps({"raw": raw, "at": int(time.time()),
                                         "reason": "legacy_processing"}) + "\n")
        os.remove(legacy)
    rec = q.recover(STATE)
    report["recovered"] += rec["recovered"]
    report["quarantined"] = rec["quarantined"]

    # media cleanup older than 7 days
    media_root = os.path.join(STATE, "media")
    for root, _dirs, files in os.walk(media_root):
        for name in files:
            path = os.path.join(root, name)
            try:
                if time.time() - os.path.getmtime(path) > 7 * 86400:
                    os.remove(path)
                    report["cleaned_media"] += 1
            except OSError:
                pass

    report["queue"] = len(read_jsonl(inbox))
    report["history"] = len(read_jsonl(os.path.join(STATE, "history.jsonl")))
    if not all(v for k, v in report["checks"].items() if k != "bound"):
        report["ok"] = False
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
