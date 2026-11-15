"""Loads the test clips in bench/audio (any format macOS can read) as 16 kHz mono float32, using macOS's afconvert."""
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

SR = 16000
CLIPS = Path(__file__).resolve().parent / "audio"


def load_mono_16k(path: Path) -> np.ndarray:
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / "clip.wav"
        subprocess.run(["afconvert", "-f", "WAVE", "-d", f"LEI16@{SR}", "-c", "1", str(path), str(wav)], check=True)
        with wave.open(str(wav)) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    return pcm.astype(np.float32) / 32768
