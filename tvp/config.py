"""Settings. Each can be overridden with an environment variable of the same name prefixed TVP_."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _int(name: str, default: int) -> int:
    return int(os.environ.get(f"TVP_{name}", default))


APP_HOST = "127.0.0.1"                            # local only, never exposed to the network
APP_PORT = _int("PORT", 8020)

# speech → text
ASR_MODEL = "bodhan-ai/indic-transcribe-core"
ASR_HALF_PRECISION = os.environ.get("TVP_ASR_FP16", "1") == "1"   # 1.85x faster, half the memory (measured)
ASR_MAX_SECONDS = 28.0                            # the model is trained on clips up to 30 s
DEFAULT_LANG = os.environ.get("TVP_LANG", "te")

# audio framing and phrase detection (one frame = 512 samples = 32 ms at 16 kHz)
SAMPLE_RATE = 16000
FRAME = 512
FRAME_MS = FRAME * 1000 / SAMPLE_RATE
VAD_MODEL = ROOT / "models" / "silero_vad.jit"
START_FRAMES = 3                                  # ~96 ms of speech starts a phrase
TENTATIVE_FRAMES = 8                              # ~256 ms of silence: start decoding speculatively
END_FRAMES = _int("END_FRAMES", 19)               # ~608 ms of silence ends the phrase
MAX_FRAMES = 625                                  # 20 s: force a cut
PREROLL_FRAMES = 10                               # keep 320 ms before speech starts
PARTIAL_EVERY_S = 0.7                             # live text refresh while speaking
PARTIAL_MAX_S = 15.0

# local language model (Apple MLX server, started by the app)
LLM_PORT = _int("LLM_PORT", 8031)
LLM_MODEL = os.environ.get("TVP_LLM_MODEL", "mlx-community/gemma-4-e4b-it-4bit")
LLM_BIN = ROOT / ".venv-llm" / "bin" / "mlx_lm.server"
LLM_TEMPERATURE = 0.2
CONTEXT_TURNS = 4                                 # earlier phrases shown to the translator

# free memory when nobody is dictating (0 = never). Both load again on the next sound or /api/wake.
LLM_IDLE_S = _int("LLM_IDLE_S", 300)              # language model (~5 GB) after 5 minutes
ASR_IDLE_S = _int("ASR_IDLE_S", 1800)             # speech model (~4.7 GB) after 30 minutes

# free online fallback (text only), used only when the user allows it
ONLINE_MODELS = ("baidu/ernie-5.5-flash-preview:free", "nvidia/nemotron-3-ultra-550b-a55b:free",
                 "google/gemma-4-31b-it:free")

GLOSSARY = ROOT / "glossary.txt"
HISTORY = ROOT / "history.jsonl"
LOGS = ROOT / "logs"
