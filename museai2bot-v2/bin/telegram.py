#!/usr/bin/env python3
"""Telegram Bot API helper for the custom.telegram connector (museai2bot v2).

Uses the registered custom.telegram credential through a surrogate, so no
bot token ever appears in this file, in arguments, or in logs. The token
sits in the URL path (https://api.telegram.org/bot<token>/METHOD), which is
how the Bot API reads it. The surrogate must be spliced raw and unencoded:
the percent-encoded form is not swapped and Telegram returns 404.

Commands:
  getme                          verify the token, print bot identity
  webhook-info                   print sanitized webhook status, never the URL
  updates --offset N --timeout S long-poll getUpdates, print raw result
  send                           stdin {"chat_id","text"} -> sendMessage
  edit                           stdin {"chat_id","message_id","text"}
  draft                          stdin {"chat_id","draft_id","text"}
                                 -> sendMessageDraft (may be unsupported)
  typing                         stdin {"chat_id","action"} -> sendChatAction
  download                       stdin {"file_id","dest_dir","file_name"}
                                 getFile + safe download under state/media
  send-photo|send-document|send-voice|send-audio
                                 stdin {"chat_id","path","caption"}
                                 multipart upload; path must be inside the
                                 controlled artifacts/ or media/ dirs
All calls retry HTTP 429 with retry_after backoff (bounded).
"""

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
try:
    from dynamic_credentials import (  # noqa: E402
        DynamicCredentialError,
        dynamic_credential_entry,
        ensure_allowed_url,
        read_json_response,
        read_response_body,
    )
except ImportError:  # clean source checkout without the platform library
    import json as _json

    class DynamicCredentialError(Exception):
        pass

    def dynamic_credential_entry(*args, **kwargs):
        raise DynamicCredentialError("credential library unavailable")

    def ensure_allowed_url(url, allowed_hosts):
        from urllib.parse import urlparse
        if urlparse(url).hostname not in allowed_hosts:
            raise DynamicCredentialError("host not allowed")

    def read_response_body(response, chunk_size=65536):
        chunks = []
        while True:
            chunk = response.read(chunk_size)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)

    def read_json_response(response):
        return _json.loads(read_response_body(response).decode("utf-8"))

CREDENTIAL = "custom.telegram"
ALLOWED_HOSTS = ["api.telegram.org"]
STATE = os.path.expanduser("~/hooks/state/telegram-inbox")
SEND_ROOTS = [os.path.join(STATE, "artifacts"), os.path.join(STATE, "media")]
MAX_DOWNLOAD = 20 * 1024 * 1024
MAX_UPLOAD = 50 * 1024 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def _surrogate():
    entry = dynamic_credential_entry(CREDENTIAL)
    placement = entry.get("placement")
    if not (isinstance(placement, dict) and "url_path_segment" in placement):
        raise DynamicCredentialError(
            f"credential is not url_path_segment: {placement!r}"
        )
    surrogate = str(entry["surrogate"]).strip()
    if not surrogate.startswith("hsurr:"):
        raise DynamicCredentialError("credential entry did not return a surrogate")
    return surrogate


def _open(request, timeout):
    return urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout)


def _request_with_retry(make_request, timeout, parse_json=True):
    last_exc = None
    for attempt in range(4):
        try:
            with _open(make_request(), timeout) as response:
                return read_json_response(response) if parse_json else read_response_body(response)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            if exc.code == 429 and attempt < 3:
                retry_after = 5
                try:
                    retry_after = int(
                        json.loads(body).get("parameters", {}).get("retry_after", 5)
                    )
                except (ValueError, AttributeError):
                    pass
                time.sleep(min(max(retry_after, 1), 30))
                last_exc = exc
                continue
            raise TelegramHTTPError(exc.code, body) from exc
    raise last_exc


class TelegramHTTPError(Exception):
    def __init__(self, code, body):
        super().__init__(f"HTTP {code}: {body}")
        self.code = code
        self.body = body


def call(method, params=None, timeout=30):
    surrogate = _surrogate()

    def make():
        url = f"https://api.telegram.org/bot{surrogate}/{method}"
        ensure_allowed_url(url, ALLOWED_HOSTS)
        if params is None:
            return urllib.request.Request(url, method="GET")
        return urllib.request.Request(
            url,
            data=json.dumps(params).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

    return _request_with_retry(make, timeout)




def call_multipart(method, fields, file_field, file_path, timeout=120):
    surrogate = _surrogate()
    boundary = "----museai2bot" + uuid.uuid4().hex
    filename = safe_basename(os.path.basename(file_path))
    with open(file_path, "rb") as fh:
        file_bytes = fh.read()
    body = b""
    for name, value in fields.items():
        if value is None:
            continue
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += f"{value}\r\n".encode()
    body += f"--{boundary}\r\n".encode()
    body += (
        f'Content-Disposition: form-data; name="{file_field}"; '
        f'filename="{filename}"\r\n'
    ).encode()
    body += b"Content-Type: application/octet-stream\r\n\r\n"
    body += file_bytes + b"\r\n"
    body += f"--{boundary}--\r\n".encode()

    def make():
        url = f"https://api.telegram.org/bot{surrogate}/{method}"
        ensure_allowed_url(url, ALLOWED_HOSTS)
        return urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )

    return _request_with_retry(make, timeout)


def _stdin_json():
    return json.load(sys.stdin)


def _print_result(result):
    message = result.get("result", {}) if isinstance(result, dict) else {}
    out = {"ok": result.get("ok") if isinstance(result, dict) else None}
    if isinstance(message, dict):
        out["message_id"] = message.get("message_id")
        for kind in ("photo", "document", "voice", "audio"):
            if kind in message:
                value = message[kind]
                if isinstance(value, list) and value:
                    out["file_id"] = value[-1].get("file_id")
                elif isinstance(value, dict):
                    out["file_id"] = value.get("file_id")
    print(json.dumps(out, ensure_ascii=False))
    return 0


def require_bound(chat_id):
    """Second binding check: sends/edits only to the bound owner chat."""
    try:
        pairing = json.load(open(os.path.join(STATE, "pairing.json"),
                                 encoding="utf-8"))
        bound = (pairing.get("bound") or {}).get("chat_id")
    except (OSError, ValueError):
        bound = None
    if bound is None or chat_id != bound:
        raise DynamicCredentialError("chat_id is not the bound owner chat")


def cmd_getme(_args):
    print(json.dumps(call("getMe"), ensure_ascii=False))
    return 0


def cmd_webhook_info(_args):
    result = call("getWebhookInfo").get("result", {})
    print(json.dumps({
        "has_url": bool(result.get("url")),
        "pending_update_count": result.get("pending_update_count"),
        "has_custom_certificate": result.get("has_custom_certificate"),
        "max_connections": result.get("max_connections"),
        "allowed_updates": result.get("allowed_updates"),
        "last_error_date": result.get("last_error_date"),
    }, ensure_ascii=False))
    return 0


def cmd_updates(args):
    result = call(
        "getUpdates",
        {"offset": args.offset, "timeout": args.timeout,
         "allowed_updates": ["message"]},
        timeout=args.timeout + 15,
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0


def cmd_send(_args):
    p = _stdin_json()
    require_bound(p["chat_id"])
    return _print_result(call("sendMessage", {"chat_id": p["chat_id"], "text": p["text"]}))


def cmd_edit(_args):
    p = _stdin_json()
    require_bound(p["chat_id"])
    return _print_result(call("editMessageText", {
        "chat_id": p["chat_id"], "message_id": p["message_id"], "text": p["text"],
    }))


def cmd_draft(_args):
    p = _stdin_json()
    require_bound(p["chat_id"])
    return _print_result(call("sendMessageDraft", {
        "chat_id": p["chat_id"], "draft_id": p["draft_id"], "text": p["text"],
    }))


def cmd_typing(_args):
    p = _stdin_json()
    require_bound(p["chat_id"])
    return _print_result(call("sendChatAction", {
        "chat_id": p["chat_id"], "action": p.get("action", "typing"),
    }))


def safe_basename(name, fallback="file.bin"):
    base = os.path.basename(str(name or "")).strip()
    base = "".join(c for c in base
                   if c not in "/\\" and ord(c) > 32 and ord(c) != 127 and c != chr(34))
    if base in ("", ".", ".."):
        base = fallback
    return base[:120]


def cmd_download(_args):
    p = _stdin_json()
    dest_dir = os.path.realpath(p["dest_dir"])
    media_root = os.path.realpath(os.path.join(STATE, "media"))
    if not (dest_dir == media_root or dest_dir.startswith(media_root + os.sep)):
        print("error: dest_dir must be under state/media", file=sys.stderr)
        return 2
    info = call("getFile", {"file_id": p["file_id"]}).get("result", {})
    file_path = info.get("file_path", "")
    file_size = info.get("file_size") or 0
    if not file_path or ".." in file_path.split("/"):
        print("error: unsafe file_path", file=sys.stderr)
        return 1
    if file_size and file_size > MAX_DOWNLOAD:
        print("error: file too large", file=sys.stderr)
        return 1
    surrogate = _surrogate()

    def make():
        url = f"https://api.telegram.org/file/bot{surrogate}/{file_path}"
        ensure_allowed_url(url, ALLOWED_HOSTS)
        return urllib.request.Request(url, method="GET")

    os.makedirs(dest_dir, exist_ok=True)
    name = safe_basename(p.get("file_name") or os.path.basename(file_path))
    dest = os.path.join(dest_dir, name)
    if not os.path.realpath(dest).startswith(dest_dir + os.sep):
        print("error: unsafe destination", file=sys.stderr)
        return 2
    tmp = dest + ".part"
    digest = hashlib.sha256()
    total = 0
    with _open(make(), 120) as response, open(tmp, "wb") as fh:
        while True:
            chunk = response.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_DOWNLOAD:
                fh.close()
                os.remove(tmp)
                print("error: downloaded file too large", file=sys.stderr)
                return 1
            digest.update(chunk)
            fh.write(chunk)
    os.replace(tmp, dest)
    os.chmod(dest, 0o600)
    print(json.dumps({
        "ok": True, "path": dest, "size": total,
        "sha256": digest.hexdigest(),
    }, ensure_ascii=False))
    return 0


def _send_file(method, file_field):
    p = _stdin_json()
    require_bound(p["chat_id"])
    path = os.path.realpath(p["path"])
    if not any(path == r or path.startswith(os.path.realpath(r) + os.sep) for r in SEND_ROOTS):
        print("error: path must be inside artifacts/ or media/", file=sys.stderr)
        return 2
    if not os.path.isfile(path):
        print("error: file not found", file=sys.stderr)
        return 2
    if os.path.getsize(path) > MAX_UPLOAD:
        print("error: file too large to upload", file=sys.stderr)
        return 2
    fields = {"chat_id": p["chat_id"]}
    if p.get("caption"):
        fields["caption"] = p["caption"][:1024]
    return _print_result(call_multipart(method, fields, file_field, path))


def main():
    parser = argparse.ArgumentParser(prog="telegram.py")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("getme")
    sub.add_parser("webhook-info")
    updates = sub.add_parser("updates")
    updates.add_argument("--offset", type=int, default=0)
    updates.add_argument("--timeout", type=int, default=25)
    for name in ("send", "edit", "draft", "typing", "download",
                 "send-photo", "send-document", "send-voice", "send-audio"):
        sub.add_parser(name)
    args = parser.parse_args()
    handlers = {
        "getme": cmd_getme,
        "webhook-info": cmd_webhook_info,
        "updates": cmd_updates,
        "send": cmd_send,
        "edit": cmd_edit,
        "draft": cmd_draft,
        "typing": cmd_typing,
        "download": cmd_download,
        "send-photo": lambda a: _send_file("sendPhoto", "photo"),
        "send-document": lambda a: _send_file("sendDocument", "document"),
        "send-voice": lambda a: _send_file("sendVoice", "voice"),
        "send-audio": lambda a: _send_file("sendAudio", "audio"),
    }
    try:
        return handlers[args.command](args)
    except TelegramHTTPError as exc:
        print(json.dumps({"ok": False, "error": f"http_{exc.code}"}),
              file=sys.stderr)
        return 1
    except DynamicCredentialError:
        print(json.dumps({"ok": False, "error": "credential_or_binding"}),
              file=sys.stderr)
        return 1
    except Exception as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__}),
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
