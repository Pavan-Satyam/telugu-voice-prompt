"""Phrase detection: a speech-probability model (Silero VAD) plus a small state machine that turns
per-frame probabilities into phrase events."""
from __future__ import annotations

import logging

import numpy as np

from . import config

log = logging.getLogger("tvp.vad")


class Endpointer:
    """Pure logic: feed one speech probability per 32 ms frame, get phrase events back.

    Events: "start" (speech began), "tentative" (short silence: a good moment to start decoding early),
    "resume" (speech continued after a tentative silence), "end" (phrase finished), "cut" (too long: forced end).
    """

    def __init__(self, start_prob: float = 0.5, end_prob: float = 0.35,
                 start_frames: int = config.START_FRAMES, tentative_frames: int = config.TENTATIVE_FRAMES,
                 end_frames: int = config.END_FRAMES, max_frames: int = config.MAX_FRAMES) -> None:
        self.start_prob, self.end_prob = start_prob, end_prob
        self.start_frames, self.tentative_frames = start_frames, tentative_frames
        self.end_frames, self.max_frames = end_frames, max_frames
        self.reset()

    def reset(self) -> None:
        self.speaking = False
        self.tentative = False
        self.voiced_run = 0
        self.silence_run = 0
        self.frames = 0

    def feed(self, prob: float) -> list[str]:
        if not self.speaking:
            self.voiced_run = self.voiced_run + 1 if prob >= self.start_prob else 0
            if self.voiced_run < self.start_frames:
                return []
            self.speaking, self.tentative = True, False
            self.frames, self.silence_run, self.voiced_run = self.start_frames, 0, 0
            return ["start"]

        events: list[str] = []
        self.frames += 1
        if prob >= self.end_prob:                       # lower bar to keep going than to start (hysteresis)
            self.silence_run = 0
            if self.tentative:
                self.tentative = False
                events.append("resume")
        else:
            self.silence_run += 1
            if self.silence_run == self.tentative_frames:
                self.tentative = True
                events.append("tentative")
            if self.silence_run >= self.end_frames:
                self.reset()
                return [*events, "end"]
        if self.frames >= self.max_frames:
            self.reset()
            events.append("cut")
        return events


class SileroVAD:
    """Speech probability for one 512-sample frame (16 kHz). Falls back to loudness if the model file is missing."""

    def __init__(self) -> None:
        self.model = None
        if config.VAD_MODEL.exists():
            import torch
            self._torch = torch
            self.model = torch.jit.load(str(config.VAD_MODEL), map_location="cpu").eval()
            self.model.reset_states()
        else:
            log.warning("%s missing: using a simple loudness detector (see README)", config.VAD_MODEL.name)
        self._noise = 0.004

    def prob(self, frame: np.ndarray) -> float:
        if self.model is not None:
            with self._torch.no_grad():
                return float(self.model(self._torch.from_numpy(frame).unsqueeze(0), config.SAMPLE_RATE))
        rms = float(np.sqrt(np.mean(frame * frame)))
        loud = rms > max(0.012, self._noise * 3.0)
        if not loud:
            self._noise = self._noise * 0.97 + rms * 0.03
        return 0.9 if loud else 0.1

    def reset(self) -> None:
        if self.model is not None:
            self.model.reset_states()
