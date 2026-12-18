#!/usr/bin/env python3
"""Local offline transcription adapter (faster-whisper).

Worker must call this for audio/voice entries:
  python3 transcribe.py <audio-path>
Prints one JSON line: {"ok":true,"text":...,"language":...} or
{"ok":false,"error":"<code>"} with distinct exit codes. Never uploads
audio anywhere; model loads local_files_only from a fixed HOME path.

Model dir: $MUSEAI2BOT_WHISPER_MODEL or ~/workspace/models/whisper-small
Optional venv: $MUSEAI2BOT_TRANSCRIBE_VENV (site-packages added if set)
Limits: path under state/media or state/artifacts, size <= 20MB,
duration <= 600s, runtime <= 300s, CPU int8, auto language.
"""

import json
import os
import signal
import subprocess
import sys

STATE = os.environ.get(
    "MUSEAI2BOT_STATE", os.path.expanduser("~/hooks/state/telegram-inbox"))
MODEL_DIR = os.environ.get(
    "MUSEAI2BOT_WHISPER_MODEL",
    os.path.expanduser("~/workspace/models/whisper-small"))
MAX_SIZE = 20 * 1024 * 1024
MAX_DURATION = 600
MAX_RUNTIME = 300

EXIT = {
    "path_not_allowed": 2,
    "too_large": 3,
    "too_long": 4,
    "engine_missing": 5,
    "model_missing": 6,
    "timeout": 7,
    "decode_failed": 8,
}


def fail(code):
    print(json.dumps({"ok": False, "error": code}))
    return EXIT[code]


def duration_seconds(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, timeout=30)
        return float(out.stdout.strip())
    except Exception:
        return None


def main():
    if len(sys.argv) != 2:
        return fail("path_not_allowed")
    path = os.path.realpath(sys.argv[1])
    roots = [os.path.realpath(os.path.join(STATE, d))
             for d in ("media", "artifacts")]
    if not any(path.startswith(r + os.sep) for r in roots):
        return fail("path_not_allowed")
    if not os.path.isfile(path):
        return fail("decode_failed")
    if os.path.getsize(path) > MAX_SIZE:
        return fail("too_large")
    dur = duration_seconds(path)
    if dur is not None and dur > MAX_DURATION:
        return fail("too_long")
    # Report a missing/incomplete model before engine checks.
    if not all(os.path.isfile(os.path.join(MODEL_DIR, name))
               for name in ("model.bin", "config.json", "tokenizer.json")):
        return fail("model_missing")
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        # Auto-select the prepared isolated venv python; no manual env.
        venv_python = os.environ.get("MUSEAI2BOT_TRANSCRIBE_VENV_PYTHON") or os.path.expanduser(
            "~/workspace/museai2bot/venv-transcribe/bin/python")
        if (os.path.isfile(venv_python)
                and os.path.realpath(venv_python) != os.path.realpath(sys.executable)
                and not os.environ.get("MUSEAI2BOT_TRANSCRIBE_REEXEC")):
            os.environ["MUSEAI2BOT_TRANSCRIBE_REEXEC"] = "1"
            os.execv(venv_python,
                     [venv_python, os.path.abspath(__file__), path])
        return fail("engine_missing")

    def on_timeout(signum, frame):
        raise TimeoutError()

    signal.signal(signal.SIGALRM, on_timeout)
    signal.alarm(MAX_RUNTIME)
    try:
        model = WhisperModel(
            MODEL_DIR, device="cpu", compute_type="int8",
            local_files_only=True)
        segments, info = model.transcribe(path, language=None,
                                          vad_filter=True)
        text = "".join(seg.text for seg in segments).strip()
    except TimeoutError:
        return fail("timeout")
    except Exception:
        return fail("decode_failed")
    finally:
        signal.alarm(0)
    print(json.dumps({
        "ok": True,
        "text": text,
        "language": getattr(info, "language", None),
        "duration": dur,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
