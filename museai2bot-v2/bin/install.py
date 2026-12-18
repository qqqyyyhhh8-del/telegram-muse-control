#!/usr/bin/env python3
"""Idempotent museai2bot install/recovery preparation.

Creates state dirs and defaults, verifies compilation, runs the
self-check. Never overwrites pairing/binding, never creates or
enables a hook, never opens a listener. Hook creation stays with the
agent via the hooks tools. Safe to run repeatedly, including under a
temporary HOME for drills.
"""

import json
import os
import py_compile
import subprocess
import sys

HOME = os.path.expanduser("~")
STATE = os.path.join(HOME, "hooks/state/telegram-inbox")
BIN = os.path.dirname(os.path.abspath(__file__))


def main():
    report = {"created": [], "kept": [], "ok": True}
    for path in (STATE, os.path.join(STATE, "media"),
                 os.path.join(STATE, "artifacts"),
                 os.path.join(HOME, "workspace/museai2bot")):
        if os.path.isdir(path):
            report["kept"].append(os.path.basename(path))
        else:
            os.makedirs(path)
            report["created"].append(os.path.basename(path))
    settings = os.path.join(STATE, "settings.json")
    if os.path.exists(settings):
        report["kept"].append("settings.json")
    else:
        json.dump({"voice": False}, open(settings, "w"))
        report["created"].append("settings.json")
    notes = os.path.join(HOME, "workspace/museai2bot/shared-notes.md")
    if os.path.exists(notes):
        report["kept"].append("shared-notes.md")
    else:
        open(notes, "w").write(
            "# museai2bot shared notes\n\nBridge notes between main chat "
            "and Telegram DM. Append dated, durable facts only. "
            "No bulk chat export.\n")
        report["created"].append("shared-notes.md")
    pairing = os.path.join(STATE, "pairing.json")
    report["pairing_present"] = os.path.exists(pairing)
    if report["pairing_present"]:
        try:
            report["bound"] = bool(json.load(open(pairing)).get("bound"))
        except ValueError:
            report["bound"] = False
            report["ok"] = False
    for name in os.listdir(BIN):
        if name.endswith(".py"):
            try:
                py_compile.compile(os.path.join(BIN, name), doraise=True)
            except Exception:
                report["ok"] = False
                report.setdefault("compile_failed", []).append(name)
    check = subprocess.run(
        [sys.executable, os.path.join(BIN, "selfcheck.py")],
        capture_output=True, text=True,
        env=dict(os.environ, HOME=HOME))
    try:
        report["selfcheck"] = json.loads(check.stdout)
    except ValueError:
        report["selfcheck"] = {"ok": False}
        report["ok"] = False
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
