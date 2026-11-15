#!/bin/zsh
# Installs Telugu Voice Prompt on this Mac. Safe to run again: finished steps are skipped, downloads resume.
#   ./install.sh                 install everything, then open the app
#   ./install.sh --no-launch     install without opening the app at the end
#   ./install.sh --rebuild-app   also rebuild the app wrapper (macOS will ask for its permissions again)
set -euo pipefail
ROOT="${0:A:h}"
cd "$ROOT"

LAUNCH=1 REBUILD=0
for arg in "$@"; do
  case "$arg" in
    --no-launch) LAUNCH=0 ;;
    --rebuild-app) REBUILD=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

MIN_MACOS=14
MIN_FREE_GB=15
RECOMMENDED_RAM_GB=16
SPEECH_MODEL="bodhan-ai/indic-transcribe-core"
SPEECH_FILES='["*.py", "*.json", "*.model", "*.safetensors", "*.txt", "*.vocab"]'
LANGUAGE_MODEL="mlx-community/gemma-4-e4b-it-4bit"
VAD_URL="https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.1/src/silero_vad/data/silero_vad.jit"
VAD_SHA256="e1122837f4154c511485fe0b9c64455f7b929c96fbb8d79fbdb336383ebd3720"
APP="$ROOT/dist/Telugu Voice Prompt.app"

step() { print -P "\n%B==> $1%b"; }
fail() { print -P "%F{red}✗ $1%f" >&2; exit 1; }
ok()   { print -P "%F{green}✓%f $1"; }

# ---------- 1. this Mac ----------
step "Checking this Mac"
[[ "$(uname -m)" == "arm64" ]] || fail "This needs a Mac with Apple Silicon (M1 or newer). Intel Macs are not supported."
macos_major="$(sw_vers -productVersion | cut -d. -f1)"
(( macos_major >= MIN_MACOS )) || fail "This needs macOS $MIN_MACOS (Sonoma) or newer; this Mac has $(sw_vers -productVersion)."
ram_gb=$(( $(sysctl -n hw.memsize) / 1024 / 1024 / 1024 ))
(( ram_gb >= RECOMMENDED_RAM_GB )) || print -P "%F{yellow}! This Mac has ${ram_gb} GB of memory; ${RECOMMENDED_RAM_GB} GB is recommended. It will work, but may be slow.%f"
free_gb=$(( $(df -k "$ROOT" | awk 'NR==2 {print $4}') / 1024 / 1024 ))
(( free_gb >= MIN_FREE_GB )) || fail "Needs about $MIN_FREE_GB GB of free disk space; only $free_gb GB free."
xcode-select -p >/dev/null 2>&1 || fail "Apple's command line tools are missing. Run:  xcode-select --install   then run ./install.sh again."
ok "Apple Silicon, macOS $(sw_vers -productVersion), ${ram_gb} GB memory, ${free_gb} GB free"

# ---------- 2. Python 3.12 ----------
step "Finding Python 3.12"
PYTHON=""
for candidate in python3.12 /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12 \
                 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12; do
  if command -v "$candidate" >/dev/null 2>&1; then PYTHON="$(command -v "$candidate")"; break; fi
done
if [[ -z "$PYTHON" ]] && command -v brew >/dev/null 2>&1; then
  echo "Installing Python 3.12 with Homebrew…"
  brew install python@3.12
  PYTHON="$(brew --prefix)/bin/python3.12"
fi
[[ -n "$PYTHON" ]] || fail "Python 3.12 is needed. Install it from https://www.python.org/downloads/macos/ (3.12.x, macOS 64-bit universal2 installer), then run ./install.sh again."
ok "$PYTHON"

# ---------- 3. three Python environments ----------
make_env() {                                     # make_env <folder> <requirements file>
  local env="$1" reqs="$2" stamp="$1/.installed"
  local want; want="$(shasum -a 256 "$reqs" | cut -d' ' -f1)"
  if [[ -f "$stamp" && "$(cat "$stamp")" == "$want" ]]; then ok "$env (already installed)"; return; fi
  [[ -x "$env/bin/python" ]] || "$PYTHON" -m venv "$env"
  "$env/bin/python" -m pip install --quiet --upgrade pip
  "$env/bin/python" -m pip install --quiet -r "$reqs"
  print -r -- "$want" > "$stamp"
  ok "$env"
}
step "Installing Python packages (first time: a few minutes, about 2 GB)"
make_env .venv-engine requirements/engine.txt
make_env .venv-llm requirements/llm.txt
make_env .venv-menubar requirements/menubar.txt

[[ -f glossary.txt ]] || cp glossary.example.txt glossary.txt   # your own word list, never overwritten

# ---------- 4. speech detector (2 MB, MIT licence) ----------
step "Speech detector"
mkdir -p models
vad_sum() { shasum -a 256 models/silero_vad.jit 2>/dev/null | cut -d' ' -f1; }
if [[ "$(vad_sum)" != "$VAD_SHA256" ]]; then
  curl -fsSL -o models/silero_vad.jit.part "$VAD_URL"
  mv models/silero_vad.jit.part models/silero_vad.jit
  [[ "$(vad_sum)" == "$VAD_SHA256" ]] || fail "The speech detector download did not match its checksum. Run ./install.sh again."
fi
ok "Silero VAD v6.2.1"

# ---------- 5. Hugging Face account (needed for the speech model) ----------
step "Hugging Face account"
if ! .venv-engine/bin/python -c "from huggingface_hub import whoami; whoami()" >/dev/null 2>&1; then
  cat <<EOF
The speech model is free, but its makers ask everyone to accept its terms first:
  1. Make a free account:            https://huggingface.co/join
  2. Open the model and click Agree: https://huggingface.co/$SPEECH_MODEL
  3. Make a "Read" token:            https://huggingface.co/settings/tokens
Then paste the token below (it is hidden as you type, and stays on this Mac).
EOF
  .venv-engine/bin/python -c "from huggingface_hub import login; login(add_to_git_credential=False)"
fi
user="$(.venv-engine/bin/python -c "from huggingface_hub import whoami; print(whoami()['name'])")" \
  || fail "Not logged in to Hugging Face. Run ./install.sh again and paste a Read token."
ok "logged in as $user"

# ---------- 6. models (about 9.4 GB the first time; resumes if interrupted) ----------
step "Speech model (Bodhan, about 4.6 GB)"
until .venv-engine/bin/python - "$SPEECH_MODEL" "$SPEECH_FILES" <<'PY'
import json, sys
from huggingface_hub import snapshot_download
from huggingface_hub.errors import GatedRepoError
try:
    snapshot_download(sys.argv[1], allow_patterns=json.loads(sys.argv[2]))
except GatedRepoError:
    print(f"\nYou have not accepted the model's terms yet. Open https://huggingface.co/{sys.argv[1]}, click Agree,")
    sys.exit(1)
PY
do
  read "?then press Enter to try again (or Ctrl-C to stop)… "
done
ok "$SPEECH_MODEL"

step "Language model (Gemma 4, about 4.8 GB)"
.venv-llm/bin/python -c "import sys; from huggingface_hub import snapshot_download; snapshot_download(sys.argv[1])" "$LANGUAGE_MODEL"
ok "$LANGUAGE_MODEL"

# ---------- 7. the app ----------
step "Menu-bar app"
BIN="$APP/Contents/MacOS/telugu-voice-prompt"
if [[ -x "$BIN" && "$BIN" -nt menubar/bundle/launcher.m && "$BIN" -nt menubar/bundle/Info.plist && "$REBUILD" == 0 ]]; then
  ok "already built (./install.sh --rebuild-app to rebuild)"
else
  ./build_app.sh >/dev/null
  ok "built: dist/Telugu Voice Prompt.app"
fi
chmod +x run.sh stop.sh build_app.sh

step "Done"
cat <<EOF
Telugu Voice Prompt is installed. Keep this folder where it is: the app runs from it.

  • The app lives in the menu bar (a microphone icon). Its window opens when you start it.
  • Hold Right Option, speak Telugu, let go: what you said is typed where your cursor is.
  • macOS asks two things the first time: "Accessibility" (so it can type for you) and the Microphone.
    Allow both. It starts working as soon as they are allowed.
  • To open it later: double-click  dist/Telugu Voice Prompt.app  (you can drag it to the Dock).
EOF
if [[ "$LAUNCH" == 1 ]]; then open "$APP"; fi
