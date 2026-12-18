#!/usr/bin/env python3
"""museai2bot v2 offline regression: isolated temp state, fictional
ids/code, mocked Telegram. No production state, no network."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error

BIN = os.path.expanduser("~/workspace/custom-connectors/custom.telegram/bin")
sys.path.insert(0, BIN)
import poll  # noqa: E402
import telegram as tg  # noqa: E402

OWNER, STRANGER, GROUP = 111111, 222222, -100999999
CODE = "TESTCODE-fictional-0001"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL"), name, detail if not cond else "")


class Mock:
    def __init__(self, batches):
        self.batches = list(batches)
        self.calls = []

    def __call__(self, method, params=None, timeout=30):
        self.calls.append((method, params))
        if method == "getUpdates":
            return {"ok": True, "result": self.batches.pop(0) if self.batches else []}
        return {"ok": True, "result": {"message_id": 1}}


def setup(pairing):
    d = tempfile.mkdtemp(prefix="museai2bot-v2-test-")
    poll.STATE = d
    poll.OFFSET_FILE = os.path.join(d, "offset")
    poll.PAIRING_FILE = os.path.join(d, "pairing.json")
    poll.INBOX_FILE = os.path.join(d, "inbox.jsonl")
    poll.LOCK_FILE = os.path.join(d, "poll.lock")
    poll.SETTINGS_FILE = os.path.join(d, "settings.json")
    poll.LATENCY_FILE = os.path.join(d, "latency.jsonl")
    with open(poll.PAIRING_FILE, "w") as fh:
        json.dump(pairing, fh)
    return d


def fresh(expires_delta=900):
    return {"code_hash": hashlib.sha256(CODE.encode()).hexdigest(),
            "expires_at": int(time.time()) + expires_delta,
            "used": False, "bound": None}


def bound():
    p = fresh()
    p["used"] = True
    p["bound"] = {"from_id": OWNER, "chat_id": OWNER, "bound_at": int(time.time())}
    return p


def msg(uid, frm, chat, ctype, **kw):
    m = {"message_id": uid, "from": {"id": frm},
         "chat": {"id": chat, "type": ctype}, "date": int(time.time())}
    m.update(kw)
    return {"update_id": uid, "message": m}


def run(mock):
    poll.call = mock
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        poll.main()
    return json.loads(buf.getvalue().strip())


def inbox():
    if not os.path.exists(poll.INBOX_FILE):
        return []
    return [json.loads(l) for l in open(poll.INBOX_FILE) if l.strip()]


# pairing guards
setup(fresh())
m = Mock([[msg(1, OWNER, OWNER, "private", text="/start WRONG")]])
check("wrong code rejected", run(m)["decision"] == "silent"
      and json.load(open(poll.PAIRING_FILE))["bound"] is None)
setup(fresh(-60))
m = Mock([[msg(1, OWNER, OWNER, "private", text=f"/start {CODE}")]])
run(m)
check("expired code rejected", json.load(open(poll.PAIRING_FILE))["bound"] is None)
setup(fresh())
m = Mock([[msg(1, OWNER, GROUP, "supergroup", text=f"/start {CODE}")]])
run(m)
check("group pairing rejected", json.load(open(poll.PAIRING_FILE))["bound"] is None)
setup(fresh())
m = Mock([[msg(1, OWNER, OWNER, "private", text=f"/start {CODE}")]])
out = run(m)
check("private binding + confirm", out["events"] == ["paired"]
      and json.load(open(poll.PAIRING_FILE))["bound"]["from_id"] == OWNER)

# media queueing + caption + typing
setup(bound())
m = Mock([[
    msg(2, OWNER, OWNER, "private",
        photo=[{"file_id": "small", "file_size": 10},
               {"file_id": "big", "file_size": 999, "width": 800, "height": 600}],
        caption="看看这个"),
    msg(3, OWNER, OWNER, "private",
        document={"file_id": "doc1", "file_size": 123, "file_name": "a.pdf",
                  "mime_type": "application/pdf"}),
    msg(4, OWNER, OWNER, "private",
        voice={"file_id": "v1", "file_size": 456, "duration": 3,
               "mime_type": "audio/ogg"}),
    msg(5, STRANGER, STRANGER, "private", text="hi"),
]])
out = run(m)
entries = inbox()
check("media queued with caption, stranger ignored",
      out["count"] == 3 and entries[0]["media"]["kind"] == "photo"
      and entries[0]["media"]["file_id"] == "big"
      and entries[0]["caption"] == "看看这个"
      and entries[1]["media"]["kind"] == "document"
      and entries[2]["media"]["kind"] == "voice")
check("typing sent on enqueue",
      sum(1 for c in m.calls if c[0] == "sendChatAction") == 3)

# oversize refused, not queued
setup(bound())
m = Mock([[msg(2, OWNER, OWNER, "private",
               document={"file_id": "big", "file_size": 30 * 1024 * 1024,
                         "file_name": "big.bin"})]])
out = run(m)
check("oversize media refused", out["count"] == 0
      and out["events"] == ["media_too_large"] and inbox() == [])

# commands
setup(bound())
m = Mock([[
    msg(2, OWNER, OWNER, "private", text="/help"),
    msg(3, OWNER, OWNER, "private", text="/voice on"),
    msg(4, OWNER, OWNER, "private", text="/status"),
    msg(5, OWNER, OWNER, "private", text="/voice off"),
]])
out = run(m)
sent_texts = [p["text"] for meth, p in m.calls if meth == "sendMessage"]
check("/help /status /voice deterministic",
      out["count"] == 0 and len(sent_texts) == 4
      and json.load(open(poll.SETTINGS_FILE))["voice"] is False
      and any("语音回复" in t for t in sent_texts))

# dedupe redelivery
setup(bound())
m = Mock([[msg(10, OWNER, OWNER, "private", text="first")],
          [msg(10, OWNER, OWNER, "private", text="first")]])
run(m)
open(poll.OFFSET_FILE, "w").write("10")
out = run(m)
check("duplicate update_id deduped", out["count"] == 0 and len(inbox()) == 1)

# helper: safe basename + download dest restriction
check("safe_basename traversal", tg.safe_basename("../../etc/passwd") == "passwd"
      and tg.safe_basename("..") == "file.bin")
sys.stdin = io.StringIO(json.dumps(
    {"file_id": "x", "dest_dir": "/tmp/evil", "file_name": "a.txt"}))
check("download dest outside media rejected", tg.cmd_download(None) == 2)

# helper: send path restriction
sys.stdin = io.StringIO(json.dumps({"chat_id": 1, "path": "/etc/passwd"}))
check("send-file outside artifacts rejected",
      tg._send_file("sendDocument", "document") == 2)

# helper: multipart body construction
captured = {}
orig_retry = tg._request_with_retry
orig_surrogate = tg._surrogate
tg._surrogate = lambda: "hsurr:test"
def fake_retry(make, timeout, parse_json=True):
    req = make()
    captured["url"] = req.full_url
    captured["body"] = req.data
    captured["ctype"] = req.headers.get("Content-type")
    return {"ok": True, "result": {"message_id": 7, "photo": [{"file_id": "pf"}]}}
tg._request_with_retry = fake_retry
artifacts = os.path.join(tg.STATE, "artifacts")
os.makedirs(artifacts, exist_ok=True)
probe = os.path.join(artifacts, "offline-probe.txt")
open(probe, "wb").write(b"probe-bytes")
sys.stdin = io.StringIO(json.dumps(
    {"chat_id": 1, "path": probe, "caption": "cap"}))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = tg._send_file("sendPhoto", "photo")
os.remove(probe)
check("multipart sendPhoto body",
      rc == 0 and b"probe-bytes" in captured["body"]
      and b'name="photo"' in captured["body"]
      and b'name="caption"' in captured["body"]
      and "multipart/form-data" in captured["ctype"])

# helper: 429 retry with retry_after
tg._request_with_retry = orig_retry
attempts = {"n": 0}
class FakeResp:
    def __init__(self):
        self._sent = False
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    def read(self, n=-1):
        if self._sent:
            return b""
        self._sent = True
        return b'{"ok": true, "result": {}}'
def flaky_open(request, timeout):
    attempts["n"] += 1
    if attempts["n"] == 1:
        raise urllib.error.HTTPError(
            request.full_url, 429, "Too Many", {},
            io.BytesIO(b'{"ok":false,"parameters":{"retry_after":1}}'))
    return FakeResp()
orig_open, orig_sleep = tg._open, tg.time.sleep
tg._open = flaky_open
slept = []
tg.time.sleep = lambda s: slept.append(s)
try:
    res = tg.call("getMe")
    check("429 backoff retry", res.get("ok") is True and attempts["n"] == 2
          and slept == [1])
finally:
    tg._open, tg.time.sleep, tg._surrogate = orig_open, orig_sleep, orig_surrogate

# selfcheck drill under isolated HOME with stale processing recovery
home = tempfile.mkdtemp(prefix="museai2bot-home-")
state = os.path.join(home, "hooks/state/telegram-inbox")
os.makedirs(os.path.join(home, "hooks/definitions"))
os.makedirs(state)
json.dump({"bound": {"from_id": 1, "chat_id": 1}}, open(os.path.join(state, "pairing.json"), "w"))
open(os.path.join(state, "offset"), "w").write("100")
json.dump({"enabled": True}, open(os.path.join(home, "hooks/definitions/telegram-inbox.json"), "w"))
with open(os.path.join(state, "processing.jsonl"), "w") as fh:
    fh.write(json.dumps({"update_id": 50, "text": "stale"}) + "\n")
    fh.write(json.dumps({"update_id": 51, "text": "done"}) + "\n")
with open(os.path.join(state, "history.jsonl"), "w") as fh:
    fh.write(json.dumps({"role": "user", "text": "done", "update_id": 51}) + "\n")
old = time.time() - 3600
os.utime(os.path.join(state, "processing.jsonl"), (old, old))
env = dict(os.environ, HOME=home)
r = subprocess.run([sys.executable, os.path.join(BIN, "selfcheck.py")],
                   capture_output=True, text=True, env=env)
rep = json.loads(r.stdout)
inbox_after = [json.loads(l) for l in open(os.path.join(state, "inbox.jsonl"))]
check("selfcheck temp-HOME recovery idempotent",
      rep["ok"] and rep["recovered"] == 1
      and [e["update_id"] for e in inbox_after] == [50]
      and not os.path.exists(os.path.join(state, "processing.jsonl")))
r2 = subprocess.run([sys.executable, os.path.join(BIN, "selfcheck.py")],
                    capture_output=True, text=True, env=env)
check("selfcheck second run no-op", json.loads(r2.stdout)["recovered"] == 0)

passed = sum(1 for _, ok in results if ok)
print(f"\n{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
