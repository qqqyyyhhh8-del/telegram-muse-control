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
import sys
from faster_whisper import WhisperModel
# Downloads the model once into the fixed HOME location; afterwards
# transcribe.py loads it with local_files_only=True, fully offline.
WhisperModel(sys.argv[1], device="cpu", compute_type="int8",
             download_root=sys.argv[2])
print("model ready")
EOF
echo "Done. Set MUSEAI2BOT_TRANSCRIBE_VENV=$VENV for the worker environment"
echo "if the venv python is not the one running transcribe.py."
