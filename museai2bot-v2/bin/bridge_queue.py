#!/usr/bin/env python3
"""museai2bot queue: claim/lease, backoff, recovery, quarantine.

Named bridge_queue (not queue) so it never shadows the stdlib queue
module for faster-whisper and other dependencies.

State files: inbox.jsonl, claimed.jsonl, done.jsonl,
quarantine.jsonl, queue.lock. Every entry must be a JSON object with
an integer update_id (history assistant lines are the only exception,
handled separately). Corrupt lines are quarantined, never dropped.
Moves write the destination before removing the source, so a crash
mid-move leaves a duplicate that recovery dedupes instead of a loss.
Completed ids (done/history) are explicitly excluded from recovery:
a claimed entry already completed is dropped, never resent.
Attempts persist across recovery for true exponential backoff.
CLI: claim | complete | fail | recover | status (JSON stdin/stdout).
"""

import fcntl
import json
import os
import sys
import time
import uuid

STATE = os.environ.get(
    "MUSEAI2BOT_STATE", os.path.expanduser("~/hooks/state/telegram-inbox"))
LEASE_SECS = 600


class _Lock:
    def __init__(self, state):
        os.makedirs(state, exist_ok=True)
        self.path = os.path.join(state, "queue.lock")

    def __enter__(self):
        self.fh = open(self.path, "a+")
        fcntl.flock(self.fh, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


def _valid(entry):
    return (isinstance(entry, dict)
            and isinstance(entry.get("update_id"), int)
            and not isinstance(entry.get("update_id"), bool))


def _read(state, name):
    entries, corrupt = [], []
    try:
        with open(os.path.join(state, name), encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    corrupt.append(line.rstrip("\n"))
                    continue
                if _valid(entry):
                    entries.append(entry)
                else:
                    corrupt.append(line.rstrip("\n"))
    except FileNotFoundError:
        pass
    return entries, corrupt


def _write(state, name, entries):
    path = os.path.join(state, name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def _quarantine(state, raws, reason):
    if not raws:
        return 0
    with open(os.path.join(state, "quarantine.jsonl"), "a",
              encoding="utf-8") as fh:
        for raw in raws:
            fh.write(json.dumps({"raw": raw, "at": int(time.time()),
                                 "reason": reason}, ensure_ascii=False) + "\n")
    return len(raws)


def _done_ids(state):
    entries, _ = _read(state, "done.jsonl")
    return {e["update_id"] for e in entries}


def _history_ids(state):
    ids = set()
    try:
        for line in open(os.path.join(state, "history.jsonl"),
                         encoding="utf-8"):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and isinstance(
                    entry.get("update_id"), int):
                ids.add(entry["update_id"])
    except OSError:
        pass
    return ids


def append_inbox(state, new_entries):
    with _Lock(state):
        inbox, corrupt = _read(state, "inbox.jsonl")
        _quarantine(state, corrupt, "inbox_corrupt")
        claimed, _ = _read(state, "claimed.jsonl")
        known = ({e["update_id"] for e in inbox}
                 | {e["update_id"] for e in claimed}
                 | _done_ids(state) | _history_ids(state))
        appended = 0
        for entry in new_entries:
            if not _valid(entry) or entry["update_id"] in known:
                continue
            known.add(entry["update_id"])
            inbox.append(entry)
            appended += 1
        if appended or corrupt:
            _write(state, "inbox.jsonl", inbox)
        return appended


def recover(state, stale=LEASE_SECS):
    with _Lock(state):
        return _recover_locked(state, stale)


def _recover_locked(state, stale=LEASE_SECS):
    now = time.time()
    inbox, corrupt = _read(state, "inbox.jsonl")
    claimed, claimed_corrupt = _read(state, "claimed.jsonl")
    quarantined = _quarantine(state, corrupt + claimed_corrupt, "corrupt")
    if corrupt:
        _write(state, "inbox.jsonl", inbox)
    completed = _done_ids(state) | _history_ids(state)
    inbox_by_id = {e["update_id"]: e for e in inbox}
    keep, recovered, changed = [], 0, bool(corrupt or claimed_corrupt)
    for entry in claimed:
        uid = entry["update_id"]
        lease = entry.get("_lease", {})
        due = (lease.get("state") == "failed"
               and now >= lease.get("next_retry_at", 0))
        stale_claim = now - lease.get("claimed_at", 0) > stale
        if uid in completed:
            # Already finished: drop the claim, never resend.
            changed = True
            continue
        if uid in inbox_by_id:
            # Crash mid-move left both copies: keep inbox, merge attempts.
            existing = inbox_by_id[uid]
            existing["_attempts"] = max(
                existing.get("_attempts", 0), lease.get("attempts", 0))
            changed = True
            continue
        if due or stale_claim:
            clean = {k: v for k, v in entry.items() if k != "_lease"}
            clean["_attempts"] = lease.get("attempts", 0)
            inbox.append(clean)
            inbox_by_id[uid] = clean
            recovered += 1
            changed = True
        else:
            keep.append(entry)
    if changed:
        # Destination (inbox) first, then source (claimed).
        _write(state, "inbox.jsonl", inbox)
        _write(state, "claimed.jsonl", keep)
    return {
        "recovered": recovered,
        "quarantined": quarantined,
        "claimed_active": len(keep),
        "backlog": len(inbox),
    }


def claim(state, limit=None):
    with _Lock(state):
        _recover_locked(state)
        claimed, _ = _read(state, "claimed.jsonl")
        now = time.time()
        if any(e.get("_lease", {}).get("state") == "active"
               and now - e["_lease"].get("claimed_at", 0) <= LEASE_SECS
               for e in claimed):
            return []
        inbox, corrupt = _read(state, "inbox.jsonl")
        _quarantine(state, corrupt, "inbox_corrupt")
        if not inbox:
            if corrupt:
                _write(state, "inbox.jsonl", [])
            return []
        lease_id = uuid.uuid4().hex
        leased = []
        for entry in inbox[:limit]:
            e = dict(entry)
            e["_lease"] = {
                "lease_id": lease_id,
                "claimed_at": int(now),
                "attempts": entry.get("_attempts", 0),
                "state": "active",
            }
            leased.append(e)
        # Destination (claimed) first, then clear source (inbox).
        _write(state, "claimed.jsonl", claimed + leased)
        _write(state, "inbox.jsonl", inbox[len(leased):])
        return [{k: v for k, v in e.items() if k != "_lease"}
                for e in leased]


def complete(state, update_ids):
    with _Lock(state):
        claimed, _ = _read(state, "claimed.jsonl")
        done, _ = _read(state, "done.jsonl")
        done_ids = {e["update_id"] for e in done}
        for uid in update_ids:
            if uid not in done_ids:
                done.append({"update_id": uid, "at": int(time.time())})
        # Destination (done) first, then remove from claimed.
        _write(state, "done.jsonl", done[-500:])
        _write(state, "claimed.jsonl",
               [e for e in claimed if e["update_id"] not in set(update_ids)])
        return {"completed": len(update_ids)}


def fail(state, update_ids, base=30):
    with _Lock(state):
        claimed, _ = _read(state, "claimed.jsonl")
        now = time.time()
        for entry in claimed:
            if entry["update_id"] in set(update_ids):
                lease = entry.setdefault("_lease", {})
                lease["attempts"] = lease.get("attempts", 0) + 1
                lease["state"] = "failed"
                lease["next_retry_at"] = int(
                    now + min(300, base * 2 ** lease["attempts"]))
        _write(state, "claimed.jsonl", claimed)
        return {"failed": len(update_ids)}


def status(state):
    inbox, corrupt = _read(state, "inbox.jsonl")
    claimed, claimed_corrupt = _read(state, "claimed.jsonl")
    now = time.time()
    return {
        "backlog": len(inbox),
        "claimed": len(claimed),
        "active_claim": sum(
            1 for e in claimed
            if e.get("_lease", {}).get("state") == "active"
            and now - e["_lease"].get("claimed_at", 0) <= LEASE_SECS),
        "failed_due": sum(
            1 for e in claimed
            if e.get("_lease", {}).get("state") == "failed"
            and now >= e["_lease"].get("next_retry_at", 0)),
        "corrupt_pending": len(corrupt) + len(claimed_corrupt),
    }


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "claim":
        print(json.dumps({"entries": claim(STATE)}, ensure_ascii=False))
    elif cmd == "complete":
        print(json.dumps(complete(STATE, json.load(sys.stdin)["update_ids"])))
    elif cmd == "fail":
        print(json.dumps(fail(STATE, json.load(sys.stdin)["update_ids"])))
    elif cmd == "recover":
        print(json.dumps(recover(STATE)))
    elif cmd == "status":
        print(json.dumps(status(STATE)))
    else:
        print(json.dumps({"error": "unknown command"}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
