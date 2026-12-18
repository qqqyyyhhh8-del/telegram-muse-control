#!/usr/bin/env python3
"""museai2bot queue with atomic claim/lease, recovery and quarantine.

Files in the state dir:
  inbox.jsonl      queued entries waiting for a worker
  claimed.jsonl    entries leased to one worker (anti-reentry)
  done.jsonl       completed update_ids (dedupe after recovery)
  quarantine.jsonl corrupt raw lines, preserved, never dropped
  queue.lock       flock serializing every queue mutation

CLI (JSON in/out):
  claim     lease all due entries to this worker; prints entries
  complete  stdin {"update_ids":[...]} mark done, drop from claimed
  fail      stdin {"update_ids":[...]} backoff and release for retry
  recover   requeue stale claims deduped; quarantine corrupt lines
  status    counts only
"""

import fcntl
import json
import os
import sys
import time
import uuid

STATE = os.path.expanduser("~/hooks/state/telegram-inbox")
LEASE_SECS = 600


def _path(state, name):
    return os.path.join(state, name)


class _Lock:
    def __init__(self, state):
        os.makedirs(state, exist_ok=True)
        self.fh = open(_path(state, "queue.lock"), "w")

    def __enter__(self):
        fcntl.flock(self.fh, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


def _read(state, name):
    """Return (entries, corrupt_raw_lines)."""
    entries, corrupt = [], []
    try:
        for line in open(_path(state, name), encoding="utf-8"):
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line))
            except ValueError:
                corrupt.append(line.rstrip("\n"))
    except OSError:
        pass
    return entries, corrupt


def _write(state, name, entries):
    tmp = _path(state, name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        for e in entries:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, _path(state, name))
    os.chmod(_path(state, name), 0o600)


def _quarantine(state, raws, reason):
    if not raws:
        return 0
    with open(_path(state, "quarantine.jsonl"), "a", encoding="utf-8") as fh:
        for raw in raws:
            fh.write(json.dumps(
                {"raw": raw, "at": int(time.time()), "reason": reason},
                ensure_ascii=False) + "\n")
    return len(raws)


def _known_ids(state):
    ids = set()
    for name in ("inbox.jsonl", "claimed.jsonl", "done.jsonl", "history.jsonl"):
        entries, _ = _read(state, name)
        for e in entries:
            if isinstance(e, dict) and e.get("update_id") is not None:
                ids.add(e["update_id"])
    return ids


def append_inbox(state, new_entries):
    """Append deduped entries under queue.lock. Returns appended count."""
    with _Lock(state):
        inbox, corrupt = _read(state, "inbox.jsonl")
        _quarantine(state, corrupt, "inbox_corrupt")
        known = _known_ids(state)
        appended = 0
        for entry in new_entries:
            uid = entry.get("update_id")
            if uid in known:
                continue
            known.add(uid)
            inbox.append(entry)
            appended += 1
        _write(state, "inbox.jsonl", inbox)
        return appended


def recover(state, stale_secs=LEASE_SECS):
    """Requeue stale/failed-due claims deduped; quarantine corrupt."""
    with _Lock(state):
        now = time.time()
        claimed, corrupt = _read(state, "claimed.jsonl")
        quarantined = _quarantine(state, corrupt, "claimed_corrupt")
        inbox, corrupt2 = _read(state, "inbox.jsonl")
        quarantined += _quarantine(state, corrupt2, "inbox_corrupt")
        known = _known_ids(state) - {e.get("update_id") for e in claimed}
        keep, recovered = [], 0
        for entry in claimed:
            lease = entry.get("_lease") or {}
            stale = now - lease.get("claimed_at", 0) > stale_secs
            failed_due = lease.get("state") == "failed" and \
                lease.get("next_retry_at", 0) <= now
            if stale or failed_due:
                uid = entry.get("update_id")
                if uid not in known:
                    clean = {k: v for k, v in entry.items() if k != "_lease"}
                    inbox.append(clean)
                    known.add(uid)
                    recovered += 1
                # already known (done/history): drop claim, no resend
            else:
                keep.append(entry)
        _write(state, "claimed.jsonl", keep)
        _write(state, "inbox.jsonl", inbox)
        return {"recovered": recovered, "quarantined": quarantined,
                "claimed_active": len(keep), "backlog": len(inbox)}


def claim(state, lease_secs=LEASE_SECS):
    """Lease all inbox entries to one worker. Empty if a claim is active."""
    recover(state, stale_secs=lease_secs)
    with _Lock(state):
        claimed, _ = _read(state, "claimed.jsonl")
        now = time.time()
        active = [e for e in claimed
                  if (e.get("_lease") or {}).get("state") == "active"
                  and now - (e.get("_lease") or {}).get("claimed_at", 0) <= lease_secs]
        if active:
            return []
        inbox, corrupt = _read(state, "inbox.jsonl")
        _quarantine(state, corrupt, "inbox_corrupt")
        if not inbox:
            return []
        lease_id = uuid.uuid4().hex
        leased = []
        for entry in inbox:
            e = dict(entry)
            prev = e.pop("_lease", {}) or {}
            e["_lease"] = {
                "id": lease_id,
                "claimed_at": int(now),
                "attempts": prev.get("attempts", 0),
                "state": "active",
            }
            leased.append(e)
        _write(state, "claimed.jsonl", claimed + leased)
        _write(state, "inbox.jsonl", [])
        return [{k: v for k, v in e.items() if k != "_lease"} for e in leased]


def complete(state, update_ids):
    with _Lock(state):
        claimed, _ = _read(state, "claimed.jsonl")
        done, _ = _read(state, "done.jsonl")
        done_ids = {e.get("update_id") for e in done}
        keep = [e for e in claimed if e.get("update_id") not in update_ids]
        for uid in update_ids:
            if uid not in done_ids:
                done.append({"update_id": uid, "at": int(time.time())})
        _write(state, "claimed.jsonl", keep)
        _write(state, "done.jsonl", done[-500:])
        return {"completed": len(update_ids), "claimed_active": len(keep)}


def fail(state, update_ids, backoff_base=30):
    with _Lock(state):
        claimed, _ = _read(state, "claimed.jsonl")
        now = time.time()
        for entry in claimed:
            if entry.get("update_id") in update_ids:
                lease = entry.setdefault("_lease", {})
                attempts = lease.get("attempts", 0) + 1
                lease.update({
                    "attempts": attempts,
                    "state": "failed",
                    "claimed_at": int(now),
                    "next_retry_at": int(now + min(300, backoff_base * (2 ** attempts))),
                })
        _write(state, "claimed.jsonl", claimed)
        return {"failed": len(update_ids)}


def status(state):
    inbox, c1 = _read(state, "inbox.jsonl")
    claimed, c2 = _read(state, "claimed.jsonl")
    now = time.time()
    active = sum(1 for e in claimed
                 if (e.get("_lease") or {}).get("state") == "active"
                 and now - (e.get("_lease") or {}).get("claimed_at", 0) <= LEASE_SECS)
    failed_due = sum(1 for e in claimed
                     if (e.get("_lease") or {}).get("state") == "failed"
                     and (e.get("_lease") or {}).get("next_retry_at", 0) <= now)
    return {"backlog": len(inbox), "claimed": len(claimed),
            "active_claim": active, "failed_due": failed_due,
            "corrupt_pending": len(c1) + len(c2)}


def main():
    state = os.environ.get("MUSEAI2BOT_STATE", STATE)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "claim":
        print(json.dumps({"entries": claim(state)}, ensure_ascii=False))
    elif cmd == "complete":
        print(json.dumps(complete(state, json.load(sys.stdin)["update_ids"])))
    elif cmd == "fail":
        print(json.dumps(fail(state, json.load(sys.stdin)["update_ids"])))
    elif cmd == "recover":
        print(json.dumps(recover(state)))
    elif cmd == "status":
        print(json.dumps(status(state)))
    else:
        print(json.dumps({"error": "unknown command"}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
