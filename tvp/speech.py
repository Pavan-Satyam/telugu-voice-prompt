"""Speech → text with Bodhan indic-transcribe-core, on the Mac's GPU. One job at a time, in its own thread.

The model can be put to sleep (freed from memory) when idle; the next job loads it again first.
"""
from __future__ import annotations

import asyncio
import gc
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import config

log = logging.getLogger("tvp.speech")
_FILES = ["*.py", "*.json", "*.model", "*.safetensors", "*.txt", "*.vocab"]


class SpeechRecognizer:
    def __init__(self) -> None:
        self._asr = None
        self._path: str | None = None
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="asr")   # keeps GPU work ordered
        self.state = "loading"
        self.languages: tuple[str, ...] = (config.DEFAULT_LANG,)

    def load(self) -> None:
        """Blocking. Call once at startup (it runs inside the speech thread)."""
        self._pool.submit(self._load).result()

    def wake(self) -> None:
        """Start loading in the background if the model is asleep. Jobs queued after this wait for it."""
        if self.state == "asleep":
            self.state = "loading"
            self._pool.submit(self._load)

    def sleep(self) -> None:
        """Free the model from memory (after jobs already queued). The next job or wake() loads it again."""
        if self.state == "ready":
            self._pool.submit(self._unload)

    def _unload(self) -> None:
        if self._asr is None:
            return
        self._asr = None
        gc.collect()
        try:
            import torch
            if torch.backends.mps.is_available():
                torch.mps.empty_cache()
        except Exception as e:                           # freeing the cache is best effort
            log.warning("could not empty the GPU cache: %s", e)
        self.state = "asleep"
        log.info("speech model asleep (freed from memory)")

    def _load(self) -> None:
        if self._asr is not None:
            self.state = "ready"
            return
        started = time.perf_counter()
        try:
            import torch
            from huggingface_hub import snapshot_download
            path = self._path or snapshot_download(config.ASR_MODEL, allow_patterns=_FILES)  # no network on reloads
            self._path = path
            if path not in sys.path:
                sys.path.insert(0, path)                 # the model's own code ships inside the download
            from indic_transcribe import LANGUAGES, IndicTranscribe
            mps = torch.backends.mps.is_available()
            dtype = torch.float16 if (config.ASR_HALF_PRECISION and mps) else None
            self._asr = IndicTranscribe.from_pretrained(path, device="mps" if mps else "cpu", dtype=dtype)
            self.languages = tuple(LANGUAGES)
            t = time.perf_counter()
            self._asr.transcribe(np.zeros(config.SAMPLE_RATE, dtype=np.float32), lang=config.DEFAULT_LANG)  # warm-up
            log.info("speech model ready (%s, load %.1fs, warm-up %.1fs)", "fp16" if dtype else "fp32",
                     t - started, time.perf_counter() - t)
            self.state = "ready"
        except Exception as e:
            self.state = f"failed: {type(e).__name__}"
            log.exception("speech model failed to load")

    def _run(self, wav: np.ndarray, lang: str) -> tuple[str, int]:
        if self._asr is None and not self.state.startswith("failed"):
            self._load()                                 # asleep: load first (runs in the speech thread)
        if self._asr is None:
            raise RuntimeError("Speech model is not ready")
        wav = wav[: int(config.ASR_MAX_SECONDS * config.SAMPLE_RATE)]
        t = time.perf_counter()
        text = self._asr.transcribe(wav, lang=lang)
        text = text[0] if isinstance(text, tuple) else text
        return text.strip(), int((time.perf_counter() - t) * 1000)

    async def transcribe(self, wav: np.ndarray, lang: str) -> tuple[str, int]:
        """Returns (text, milliseconds spent)."""
        return await asyncio.get_running_loop().run_in_executor(self._pool, self._run, wav, lang)
