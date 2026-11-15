#!/bin/zsh
# Start Telugu Voice Prompt on http://127.0.0.1:8020 (this Mac only). It starts its own local language model.
cd "$(dirname "$0")"
mkdir -p logs
if [[ ! -x .venv-engine/bin/python ]]; then
  echo "Not installed yet: run ./install.sh first." >&2
  exit 1
fi
exec .venv-engine/bin/python app.py
