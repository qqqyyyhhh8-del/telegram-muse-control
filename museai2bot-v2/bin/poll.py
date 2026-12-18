#!/usr/bin/env python3
"""museai2bot inbox poller v2, run by the telegram-inbox event hook.

One getUpdates long-poll per run. Behaviour:
- Unbound: only a private-chat "/start <code>" matching the stored
  SHA-256 hash of the one-time pairing code (15 minute expiry) binds
  that from.id + chat.id. Binding is single-use and cannot be changed
  by later messages. Only invited groups can use the separate text worker.
- Bound: text and media (photo/document/audio/voice + caption) from
  the bound private chat are appended to inbox.jsonl (persisted before
  the offset advances), a typing action is sent immediately, and the
  hook wakes the worker. /help, /status and /voice on|off are answered
  deterministically here. Oversize media is refused with a notice.
- Prints one JSON decision line for the hook wrapper. Never prints
  message text, the pairing code, ids, or credentials.
"""

import fcntl
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bridge_queue as q  # noqa: E402
import group_chat  # noqa: E402
import watchdog  # noqa: E402
from telegram import call  # noqa: E402

STATE = os.path.expanduser("~/hooks/state/telegram-inbox")
OFFSET_FILE = os.path.join(STATE, "offset")
PAIRING_FILE = os.path.join(STATE, "pairing.json")
INBOX_FILE = os.path.join(STATE, "inbox.jsonl")
LOCK_FILE = os.path.join(STATE, "poll.lock")
SETTINGS_FILE = os.path.join(STATE, "settings.json")
LATENCY_FILE = os.path.join(STATE, "latency.jsonl")
CONFIRM_TEXT = "绑定成功啦 🎉 以后在这里跟我聊天就行，我是 Muse。"
MAX_MEDIA = 20 * 1024 * 1024
HELP_TEXT = (
    "我是 Muse，在这里可以直接跟我聊天，也可以发图片、文件、语音给我看。\n"
    "让我生成图片或文件时直接说就行，我会把成品发回来。\n"
    "/voice on|off 切换语音回复\n/status 查看状态\n/help 查看帮助\n"
    "/botid 查看本 Bot 的群聊配对信息"
)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else default
    except (OSError, ValueError):
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def extract_media(msg):
    """Return (kind, descriptor) for supported media, else (None, None)."""
    if msg.get("photo"):
        largest = max(msg["photo"], key=lambda p: p.get("file_size") or 0)
        return "photo", {
            "file_id": largest.get("file_id"),
            "file_size": largest.get("file_size"),
            "width": largest.get("width"),
            "height": largest.get("height"),
        }
    for kind in ("document", "audio", "voice"):
        if msg.get(kind):
            d = msg[kind]
            return kind, {
                "file_id": d.get("file_id"),
                "file_size": d.get("file_size"),
                "file_name": d.get("file_name"),
                "mime_type": d.get("mime_type"),
                "duration": d.get("duration"),
            }
    return None, None


def status_text(settings):
    def count_lines(path):
        try:
            return sum(1 for l in open(path, encoding="utf-8") if l.strip())
        except OSError:
            return 0

    lines = [
        "状态：已绑定，监听中",
        f"语音回复：{'开' if settings.get('voice') else '关'}",
        f"队列积压：{count_lines(INBOX_FILE)}",
        f"历史记录：{count_lines(os.path.join(STATE, 'history.jsonl'))} 条",
    ]
    try:
        lat = [json.loads(l) for l in open(LATENCY_FILE, encoding="utf-8") if l.strip()]
        if lat:
            last = lat[-1]
            seg = []
            if last.get("queued_at") and last.get("sent_at"):
                seg.append(f"入队到回复 {last['sent_at'] - last['queued_at']} 秒")
            if seg:
                lines.append("最近一轮：" + "，".join(seg))
    except (OSError, ValueError):
        pass
    return "\n".join(lines)


def main():
    os.makedirs(STATE, exist_ok=True)
    os.chmod(STATE, 0o700)
    for sub in ("media", "artifacts"):
        os.makedirs(os.path.join(STATE, sub), exist_ok=True)
    with open(LOCK_FILE, "a+") as lock_fh:
        try:
            fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print(json.dumps({"decision": "silent", "reason": "already polling"}))
            return 0
        return poll_once()


def poll_once():
    try:
        with open(OFFSET_FILE) as file:
            offset = int(file.read().strip())
    except (OSError, ValueError):
        offset = 0
    pairing = load_json(PAIRING_FILE, {"bound": None})
    bound = pairing.get("bound")
    settings = load_json(SETTINGS_FILE, {"voice": False})
    recovery = q.recover(STATE)

    try:
        result = call(
            "getUpdates",
            {"offset": offset, "timeout": 25, "allowed_updates": ["message"]},
            timeout=40,
        )
    except Exception as exc:
        code = getattr(exc, "code", None)
        watchdog.heartbeat(STATE, error=watchdog.error_class(code))
        kind = "conflict_409" if code == 409 else (
            f"http_{code}" if code else type(exc).__name__
        )
        print(json.dumps({"decision": "silent", "error": kind}))
        return 0

    if not result.get("ok") or not isinstance(result.get("result"), list):
        error = watchdog.error_class(result.get("error_code"))
        watchdog.heartbeat(STATE, error=error)
        print(json.dumps({"decision": "silent", "error": error}))
        return 0
    updates = result["result"]
    queued_ids = set()
    try:
        with open(INBOX_FILE, encoding="utf-8") as fh:
            for line in fh:
                try:
                    queued_ids.add(json.loads(line)["update_id"])
                except (ValueError, KeyError):
                    pass
    except OSError:
        pass

    events = []
    if recovery.get("recovered"):
        events.append("recovered")
    if recovery.get("quarantined"):
        events.append("quarantined")
    queued = 0
    max_update_id = None
    pending_entries = []
    batch_seen = set()
    for update in sorted(updates, key=lambda u: u.get("update_id", 0)):
        update_id = update.get("update_id")
        if not isinstance(update_id, int) or update_id < offset:
            continue
        max_update_id = update_id
        msg = update.get("message") or {}
        chat = msg.get("chat") or {}
        sender = msg.get("from") or {}
        text = msg.get("text")
        caption = msg.get("caption")
        if chat.get("type") in ("group", "supergroup") and bound:
            try:
                group_chat.receive(STATE, bound, update_id, msg, call)
            except (group_chat.CommandError, OSError, ValueError, TypeError, KeyError):
                events.append("group_command_failed")
            continue
        if chat.get("type") != "private" or sender.get("is_bot"):
            continue
        if bound is None:
            if isinstance(text, str):
                parts = text.split(maxsplit=1)
                if len(parts) == 2 and parts[0] == "/start":
                    digest = hashlib.sha256(parts[1].strip().encode()).hexdigest()
                    if (
                        not pairing.get("used")
                        and time.time() < pairing.get("expires_at", 0)
                        and hmac.compare_digest(digest, pairing.get("code_hash", ""))
                    ):
                        bound = {
                            "from_id": sender.get("id"),
                            "chat_id": chat.get("id"),
                            "bound_at": int(time.time()),
                        }
                        pairing["bound"] = bound
                        pairing["used"] = True
                        save_json(PAIRING_FILE, pairing)
                        try:
                            call("sendMessage",
                                 {"chat_id": bound["chat_id"], "text": CONFIRM_TEXT})
                            events.append("paired")
                        except Exception:
                            events.append("paired_send_failed")
            continue
        if sender.get("id") != bound["from_id"] or chat.get("id") != bound["chat_id"]:
            continue
        # bound owner commands, answered deterministically
        if isinstance(text, str) and text.strip() in ("/help", "/status", "/botid",
                                                       "/voice on", "/voice off"):
            cmd = text.strip()
            try:
                if cmd == "/help":
                    reply = HELP_TEXT
                elif cmd == "/botid":
                    me = call("getMe")["result"]
                    reply = f"{me['id']} @{me['username']}"
                elif cmd == "/status":
                    reply = status_text(settings)
                else:
                    settings["voice"] = cmd == "/voice on"
                    save_json(SETTINGS_FILE, settings)
                    reply = "语音回复已开启 🎙️" if settings["voice"] else "语音回复已关闭，继续文字回复。"
                call("sendMessage", {"chat_id": bound["chat_id"], "text": reply})
                events.append("command")
            except Exception:
                events.append("command_send_failed")
            continue
        kind, media = extract_media(msg)
        if kind is None and not isinstance(text, str):
            continue
        if media and (media.get("file_size") or 0) > MAX_MEDIA:
            try:
                call("sendMessage", {
                    "chat_id": bound["chat_id"],
                    "text": "这个文件太大了（超过 20MB），我下载不了，换个小一点的发我吧。",
                })
                events.append("media_too_large")
            except Exception:
                events.append("media_too_large_send_failed")
            continue
        if update_id in queued_ids or update_id in batch_seen:
            continue
        batch_seen.add(update_id)
        entry = {
            "update_id": update_id,
            "text": text if isinstance(text, str) else None,
            "caption": caption if isinstance(caption, str) else None,
            "media": ({"kind": kind, **media} if kind else None),
            "date": msg.get("date"),
            "queued_at": int(time.time()),
        }
        pending_entries.append(entry)
    if pending_entries:
        queued = q.append_inbox(STATE, pending_entries)
        if queued:
            try:
                call("sendChatAction",
                     {"chat_id": bound["chat_id"], "action": "typing"},
                     timeout=10)
            except Exception:
                events.append("typing_failed")

    if max_update_id is not None:
        tmp = OFFSET_FILE + ".tmp"
        with open(tmp, "w") as fh:
            fh.write(str(max_update_id + 1))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, OFFSET_FILE)

    backlog = q.status(STATE)
    watchdog.heartbeat(STATE)
    wake = queued > 0 or (
        backlog["backlog"] > 0 and backlog["active_claim"] == 0)
    print(json.dumps({
        "decision": "wake" if wake else "silent",
        "count": queued,
        "backlog": backlog["backlog"],
        "seen": len(updates),
        "events": events,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
