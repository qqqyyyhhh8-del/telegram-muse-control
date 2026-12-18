#!/usr/bin/env python3
"""museai2bot reply pipeline: real incremental updates with stage records.

Worker must use this instead of ad-hoc sends:
  start   stdin {"update_ids":[...],"queued_at":epoch}
          typing + placeholder send; prints {"message_id":...}
  update  stdin {"message_id":id,"text":"...","stage":"..."}
          draft attempt, edit fallback; records stage
  finish  stdin {"message_id":id|null,"text":"final",
                 "entries":[{"update_id":id,"text":"..."}],
                 "queued_at":epoch}
          split >3500, edit placeholder with first chunk, send rest,
          append history + latency, complete queue claim. Dedupes
          update_ids already in history (no resend after recovery).
Stages append to stages.jsonl {stage, at, update_ids}. No chat text
is recorded in stages or latency.
"""

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bridge_queue as q  # noqa: E402
from telegram import call  # noqa: E402

STATE = os.environ.get(
    "MUSEAI2BOT_STATE", os.path.expanduser("~/hooks/state/telegram-inbox"))
CHUNK = 3500


def bound_chat():
    pairing = json.load(open(os.path.join(STATE, "pairing.json"), encoding="utf-8"))
    return pairing["bound"]["chat_id"]


def record_stage(stage, update_ids):
    with open(os.path.join(STATE, "stages.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"stage": stage, "at": int(time.time()),
                             "update_ids": update_ids}) + "\n")


def history_ids():
    ids = set()
    try:
        for line in open(os.path.join(STATE, "history.jsonl"), encoding="utf-8"):
            if line.strip():
                e = json.loads(line)
                if e.get("update_id") is not None:
                    ids.add(e["update_id"])
    except OSError:
        pass
    return ids


def split_text(text):
    return [text[i:i + CHUNK] for i in range(0, len(text), CHUNK)] or [""]


def cmd_start(p):
    chat = bound_chat()
    call("sendChatAction", {"chat_id": chat, "action": "typing"}, timeout=10)
    result = call("sendMessage", {"chat_id": chat, "text": "想一下…"})
    record_stage("placeholder", p.get("update_ids", []))
    return {"message_id": result.get("result", {}).get("message_id")}


def cmd_update(p):
    chat = bound_chat()
    text = p["text"][:CHUNK]
    draft_ok = False
    try:
        result = call("sendMessageDraft", {
            "chat_id": chat, "draft_id": int(p["message_id"]), "text": text})
        draft_ok = result.get("ok") is True
    except Exception:
        draft_ok = False
    if not draft_ok:
        call("editMessageText", {"chat_id": chat,
                                 "message_id": p["message_id"], "text": text})
    record_stage(p.get("stage", "update"), p.get("update_ids", []))
    return {"ok": True, "via": "draft" if draft_ok else "edit"}


def cmd_finish(p):
    chat = bound_chat()
    entries = p.get("entries", [])
    update_ids = [e["update_id"] for e in entries]
    already = history_ids()
    fresh = [e for e in entries if e["update_id"] not in already]
    if entries and not fresh:
        q.complete(STATE, update_ids)
        record_stage("finish_deduped", update_ids)
        return {"ok": True, "deduped": True, "sent": 0}
    chunks = split_text(p["text"])
    sent = 0
    for i, chunk in enumerate(chunks):
        if i == 0 and p.get("message_id"):
            call("editMessageText", {"chat_id": chat,
                                     "message_id": p["message_id"],
                                     "text": chunk})
        else:
            call("sendMessage", {"chat_id": chat, "text": chunk})
        sent += 1
        record_stage(f"chunk_{i + 1}_of_{len(chunks)}", update_ids)
    hist_path = os.path.join(STATE, "history.jsonl")
    lines = []
    try:
        lines = [l for l in open(hist_path, encoding="utf-8") if l.strip()]
    except OSError:
        pass
    for e in fresh:
        lines.append(json.dumps(
            {"role": "user", "text": e.get("text") or "",
             "update_id": e["update_id"]}, ensure_ascii=False) + "\n")
    lines.append(json.dumps(
        {"role": "assistant", "text": p["text"]}, ensure_ascii=False) + "\n")
    tmp = hist_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.writelines(lines[-40:])
    os.replace(tmp, hist_path)
    with open(os.path.join(STATE, "latency.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "update_id": update_ids[-1] if update_ids else None,
            "queued_at": p.get("queued_at"),
            "sent_at": int(time.time()),
        }) + "\n")
    q.complete(STATE, update_ids)
    record_stage("finish", update_ids)
    return {"ok": True, "deduped": False, "sent": sent}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    p = json.load(sys.stdin)
    handlers = {"start": cmd_start, "update": cmd_update, "finish": cmd_finish}
    if cmd not in handlers:
        print(json.dumps({"ok": False, "error": "unknown command"}))
        return 2
    try:
        print(json.dumps(handlers[cmd](p), ensure_ascii=False))
        return 0
    except Exception as exc:
        code = getattr(exc, "code", None)
        print(json.dumps({"ok": False,
                          "error": f"http_{code}" if code else type(exc).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
