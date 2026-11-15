"""Microphone → 16 kHz mono 16-bit frames of 512 samples (32 ms), the format the engine expects."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable

import numpy as np

log = logging.getLogger("menubar.audio")
RATE = 16000
FRAME = 512
OnFrame = Callable[[bytes, float], None]          # (pcm bytes, loudness 0..1)


class Resampler:
    """Streaming linear-interpolation resampler with a box pre-filter (enough for speech recognition)."""

    def __init__(self, src_rate: float, dst_rate: float = RATE) -> None:
        self.step = src_rate / dst_rate
        self._pos = 0.0                            # position of the next output sample, in input samples
        self._tail = np.zeros(0, dtype=np.float32)

    def process(self, block: np.ndarray) -> np.ndarray:
        if self.step == 1.0:
            return block.astype(np.float32)
        x = np.concatenate([self._tail, block.astype(np.float32)])
        width = max(1, int(round(self.step)))
        if width > 1:                              # average neighbours: a cheap low-pass before thinning
            x_f = np.convolve(x, np.ones(width, dtype=np.float32) / width, mode="same")
        else:
            x_f = x
        positions = np.arange(self._pos, len(x) - 1, self.step)
        out = np.interp(positions, np.arange(len(x)), x_f).astype(np.float32)
        next_pos = (positions[-1] + self.step) if len(positions) else self._pos
        keep = min(int(next_pos), len(x))          # keep the input still needed for the next block
        self._tail = x[keep:]
        self._pos = next_pos - keep
        return out


class Framer:
    """Collects float samples at 16 kHz and emits whole 512-sample int16 frames."""

    def __init__(self, on_frame: OnFrame) -> None:
        self.on_frame = on_frame
        self._buf = np.zeros(0, dtype=np.float32)

    def push(self, samples: np.ndarray) -> None:
        self._buf = np.concatenate([self._buf, samples])
        while len(self._buf) >= FRAME:
            frame, self._buf = self._buf[:FRAME], self._buf[FRAME:]
            clipped = np.clip(frame, -1.0, 1.0)
            pcm = (clipped * 32767).astype("<i2").tobytes()
            self.on_frame(pcm, float(np.sqrt(np.mean(clipped * clipped))))


class Mic:
    """Opens the default microphone only while dictating (the orange dot shows only then)."""

    def __init__(self, on_frame: OnFrame) -> None:
        self.on_frame = on_frame
        self._stream = None
        self._lock = threading.Lock()

    def start(self) -> None:
        import sounddevice as sd
        with self._lock:
            if self._stream is not None:
                return
            framer = Framer(self.on_frame)
            try:                                   # ask CoreAudio for 16 kHz directly
                stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=FRAME,
                                        callback=lambda data, *_: framer.push(data[:, 0].copy()))
            except Exception as e:                 # device can't: capture natively and resample here
                log.info("16 kHz not available (%s); resampling", e)
                native = sd.query_devices(kind="input")["default_samplerate"]
                resampler = Resampler(native)
                stream = sd.InputStream(samplerate=native, channels=1, dtype="float32",
                                        callback=lambda data, *_: framer.push(resampler.process(data[:, 0])))
            stream.start()
            self._stream = stream

    def stop(self) -> None:
        with self._lock:
            stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception as e:
                log.warning("closing the microphone failed: %s", e)
