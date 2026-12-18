#!/usr/bin/env bash
# Optional, opt-in: isolated faster-whisper environment + model prep.
# NOT run automatically. Review before executing; it downloads packages
# and a model from the network. Nothing here uploads user audio.
set -euo pipefail

VENV="${MUSEAI2BOT_TRANSCRIBE_VENV:-$HOME/workspace/museai2bot/venv-transcribe}"
MODEL_DIR="${MUSEAI2BOT_WHISPER_MODEL:-$HOME/workspace/models/whisper-small}"
MODEL_NAME="${MUSEAI2BOT_WHISPER_MODEL_NAME:-small}"

if [ "${1:-}" != "--yes" ]; then
  echo "Dry description only. Re-run with --yes to install into:"
  echo "  venv:  $VENV"
  echo "  model: $MODEL_DIR (faster-whisper '$MODEL_NAME', CPU int8)"
  exit 0
fi

python3 -m venv "$VENV"
"$VENV/bin/pip" install --upgrade pip
"$VENV/bin/pip" install faster-whisper
mkdir -p "$MODEL_DIR"
"$VENV/bin/python" - "$MODEL_NAME" "$MODEL_DIR" <<'EOF'
import os
import sys
from faster_whisper.utils import download_model
# download_model with output_dir produces a real model directory
# (unlike WhisperModel(download_root=...), which is a cache layout).
download_model(sys.argv[1], output_dir=sys.argv[2])
missing = [name for name in ("model.bin", "config.json", "tokenizer.json")
           if not os.path.isfile(os.path.join(sys.argv[2], name))]
if missing:
    raise SystemExit(f"model incomplete, missing: {missing}")
print("model ready")
EOF
echo "Done. transcribe.py auto-selects $VENV/bin/python; no env needed."
