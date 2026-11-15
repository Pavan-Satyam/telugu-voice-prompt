"""One live dictation: microphone frames in; phrase events, streamed English and the final prompt out.

Flow per phrase:
  frames → speech detector → [while speaking] live text every ~0.7 s
         → short silence (≈0.25 s): start the final decode early ("speculative")
         → silence confirmed (≈0.6 s): use that early result → translate (streamed) → done
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass

import numpy as np

from . import config, history, prompts
from .llm import LLM, LLMUnavailable
from .speech import SpeechRecognizer
from .vad import Endpointer, SileroVAD

log = logging.getLogger("tvp.session")
Send = Callable[[dict], Awaitable[None]]
MIN_PHRASE_FRAMES = 8          # shorter than ~0.25 s of sound is a click or a cough, not a phrase
TRANSLATE_TOKENS = 200
TRANSLATE_ATTEMPTS = 2          # one retry when the model gives no answer (e.g. the Mac is short of memory)
COMPOSE_TOKENS = 700


@dataclass
class Phrase:
    id: int
    original: str = ""
    english: str = ""
    dropped: bool = False


class Session:
    def __init__(self, send: Send, speech: SpeechRecognizer, llm: LLM) -> None:
        self._send, self.speech, self.llm = send, speech, llm
        self.lang = config.DEFAULT_LANG
        self.allow_online = False
        self.auto_compose = True
        self.translate = True                             # off: only the spoken-language text is wanted
        self.style = "prompt"
        self.glossary = prompts.load_glossary()
        self.phrases: dict[int, Phrase] = {}

        self.vad, self.endpointer = SileroVAD(), Endpointer()
        self._residual = np.zeros(0, dtype=np.int16)
        self._preroll: deque[np.ndarray] = deque(maxlen=config.PREROLL_FRAMES)
        self._frames: list[np.ndarray] = []
        self._phrase_id = 0
        self._ended = 0                                   # id of the last phrase that finished
        self._spec: asyncio.Future | None = None          # early decode started during a short silence
        self._spec_valid = False
        self._partial: asyncio.Task | None = None
        self._last_partial = 0.0

        self._out: asyncio.Queue = asyncio.Queue()        # keeps messages to the page in order
        self._finals: asyncio.Queue = asyncio.Queue()
        self._translations: asyncio.Queue = asyncio.Queue()
        self._bg: set[asyncio.Task] = set()
        self._workers = [asyncio.create_task(c) for c in
                         (self._sender(), self._final_worker(), self._translate_worker())]

    # ---------- plumbing ----------
    def _emit(self, **message) -> None:
        self._out.put_nowait(message)

    async def _sender(self) -> None:
        while True:
            message = await self._out.get()
            try:
                await self._send(message)
            except Exception:                              # the page went away; stop quietly
                return

    def _spawn(self, coro: Coroutine) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)
        task.add_done_callback(lambda t: t.cancelled() or t.exception())   # never leave an unread error
        return task

    async def close(self) -> None:
        for task in [*self._workers, *self._bg]:
            task.cancel()

    # ---------- audio in ----------
    def on_audio(self, data: bytes) -> None:
        """Raw 16 kHz mono 16-bit samples, any chunk size."""
        pcm = np.frombuffer(data, dtype="<i2")
        if self._residual.size:
            pcm = np.concatenate([self._residual, pcm])
        whole = len(pcm) // config.FRAME
        for i in range(whole):
            self._on_frame(pcm[i * config.FRAME:(i + 1) * config.FRAME].astype(np.float32) / 32768.0)
        self._residual = pcm[whole * config.FRAME:].copy()

    def _on_frame(self, frame: np.ndarray) -> None:
        was_speaking = self.endpointer.speaking
        events = self.endpointer.feed(self.vad.prob(frame))
        if was_speaking:
            self._frames.append(frame)
        elif "start" in events:
            self._frames = [*self._preroll, frame]
            self._preroll.clear()
            self._begin_phrase()
        else:
            self._preroll.append(frame)
        for event in events:
            if event == "tentative":
                self._speculate()
            elif event == "resume":
                self._spec_valid = False
            elif event in ("end", "cut"):
                self._finish_phrase(silence_frames=self.endpointer.end_frames if event == "end" else 0)
        if self.endpointer.speaking and not self.endpointer.tentative:
            self._maybe_partial()

    def _begin_phrase(self) -> None:
        self._phrase_id += 1
        self.phrases[self._phrase_id] = Phrase(self._phrase_id)
        self._spec, self._spec_valid = None, False
        self._last_partial = time.monotonic()
        self._emit(type="speech", id=self._phrase_id)

    def _speculate(self) -> None:
        self._spec = asyncio.ensure_future(self.speech.transcribe(np.concatenate(self._frames), self.lang))
        self._spec.add_done_callback(lambda f: f.cancelled() or f.exception())
        self._spec_valid = True

    def _maybe_partial(self) -> None:
        now = time.monotonic()
        seconds = len(self._frames) * config.FRAME / config.SAMPLE_RATE
        busy = self._partial is not None and not self._partial.done()
        if busy or now - self._last_partial < config.PARTIAL_EVERY_S or not 0.6 <= seconds <= config.PARTIAL_MAX_S:
            return
        self._last_partial = now
        self._partial = self._spawn(self._run_partial(self._phrase_id, np.concatenate(self._frames)))

    async def _run_partial(self, pid: int, audio: np.ndarray) -> None:
        text, _ = await self.speech.transcribe(audio, self.lang)
        if text and pid > self._ended:                    # ignore if the phrase already finished
            self._emit(type="partial", id=pid, text=text)

    def _finish_phrase(self, silence_frames: int) -> None:
        pid, frames = self._phrase_id, self._frames
        spec = self._spec if self._spec_valid else None
        self._frames, self._spec, self._spec_valid, self._ended = [], None, False, pid
        if len(frames) - silence_frames < MIN_PHRASE_FRAMES:
            self.phrases.pop(pid, None)
            self._emit(type="final", id=pid, text="")
            return
        silence_ms = silence_frames * config.FRAME_MS
        self._finals.put_nowait(("phrase", pid, np.concatenate(frames), spec, time.monotonic(), silence_ms))

    # ---------- phrase → text → English ----------
    async def _final_worker(self) -> None:
        while True:
            item = await self._finals.get()
            if item[0] in ("compose", "flush"):
                await self._translations.put(item)        # stays behind phrases still being processed
                continue
            _, pid, audio, spec, ended_at, silence_ms = item
            try:
                try:
                    text, ms = await spec if spec is not None else await self.speech.transcribe(audio, self.lang)
                except Exception:
                    if spec is None:
                        raise
                    text, ms = await self.speech.transcribe(audio, self.lang)   # early decode failed: redo
            except Exception as e:
                log.exception("speech-to-text failed")
                self._emit(type="error", message=f"Couldn't transcribe that phrase ({type(e).__name__})")
                continue
            phrase = self.phrases.get(pid)
            if phrase is None:                            # cleared meanwhile
                continue
            phrase.original = text
            self._emit(type="final", id=pid, text=text, audio_s=round(len(audio) / config.SAMPLE_RATE, 1),
                       asr_ms=ms, early=spec is not None)
            if text and self.translate:
                await self._translations.put(("phrase", pid, ended_at, silence_ms))
            elif text:
                phrase.english = ""                       # not asked for
            else:
                self.phrases.pop(pid, None)

    async def _translate_worker(self) -> None:
        while True:
            item = await self._translations.get()
            try:
                if item[0] == "flush":                    # everything asked for before this is finished
                    self._emit(type="flushed", tag=item[1])
                elif item[0] == "compose":
                    await self._compose(item[1])
                else:
                    await self._translate(*item[1:])
            except Exception as e:
                log.exception("language model step failed")
                self._emit(type="error", message=f"Language model problem ({type(e).__name__})")

    async def _translate(self, pid: int, ended_at: float, silence_ms: float) -> None:
        phrase = self.phrases.get(pid)
        if phrase is None or phrase.dropped:
            return
        context = [(p.original, p.english) for p in self.phrases.values()
                   if p.id < pid and p.english and not p.dropped]
        messages = prompts.translate_messages(phrase.original, self.lang, context, self.glossary)
        backend: list[str] = []
        parts: list[str] = []
        started, first_ms = time.monotonic(), None
        for attempt in range(TRANSLATE_ATTEMPTS):
            try:
                async for piece in self.llm.stream(messages, TRANSLATE_TOKENS, self.allow_online, backend):
                    if first_ms is None:
                        first_ms = int((time.monotonic() - started) * 1000)
                    parts.append(piece)
                    self._emit(type="en_delta", id=pid, text=piece)
                break
            except LLMUnavailable as e:
                log.warning("translation of phrase %s failed (attempt %s): %s", pid, attempt + 1, e)
                if parts or attempt + 1 == TRANSLATE_ATTEMPTS:   # never retry after text was shown
                    self._emit(type="en_error", id=pid, message=str(e))
                    return
        done = time.monotonic()
        phrase.english = prompts.clean_translation("".join(parts))
        self._emit(type="en_done", id=pid, text=phrase.english, backend=backend[0] if backend else "",
                   first_ms=first_ms, translate_ms=int((done - started) * 1000),
                   latency_ms=int((done - ended_at) * 1000 + silence_ms))

    async def _compose(self, style: str) -> None:
        live = [p for p in self.phrases.values() if p.original and not p.dropped]
        if not live:
            self._emit(type="prompt_error", message="Say something first, then I can write the prompt.")
            return
        original = "\n".join(p.original for p in live)               # one phrase per line helps the model keep them all
        english = "\n".join(p.english or "(not translated)" for p in live)
        messages = prompts.compose_messages(original, english, self.lang, style, self.glossary)
        backend: list[str] = []
        parts: list[str] = []
        started = time.monotonic()
        self._emit(type="prompt_start", style=style)
        try:
            async for piece in self.llm.stream(messages, COMPOSE_TOKENS, self.allow_online, backend):
                parts.append(piece)
                self._emit(type="prompt_delta", text=piece)
        except LLMUnavailable as e:
            self._emit(type="prompt_error", message=str(e))
            return
        prompt = "".join(parts).strip()
        self._emit(type="prompt_done", text=prompt, backend=backend[0] if backend else "",
                   ms=int((time.monotonic() - started) * 1000))
        history.append({"lang": self.lang, "style": style, "original": original, "english": english,
                        "prompt": prompt})

    # ---------- messages from the page ----------
    def on_message(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "config":
            if message.get("lang") in self.speech.languages:
                self.lang = message["lang"]
            self.allow_online = bool(message.get("online", self.allow_online))
            self.auto_compose = bool(message.get("auto_compose", self.auto_compose))
            self.translate = bool(message.get("translate", self.translate))
            if message.get("style") in prompts.STYLES:
                self.style = message["style"]
            pause_ms = message.get("pause_ms")
            if isinstance(pause_ms, (int, float)) and 300 <= pause_ms <= 2000:
                self.endpointer.end_frames = round(pause_ms / config.FRAME_MS)
        elif kind == "stop":                              # microphone turned off: finish what was being said
            if self.endpointer.speaking:
                self.endpointer.reset()
                self._finish_phrase(silence_frames=0)
            self._residual = np.zeros(0, dtype=np.int16)
            self._preroll.clear()
            self.vad.reset()
            if self.auto_compose and self.phrases:
                self._finals.put_nowait(("compose", self.style))
        elif kind == "compose":
            style = message.get("style")
            self._finals.put_nowait(("compose", style if style in prompts.STYLES else self.style))
        elif kind == "drop":
            phrase = self.phrases.get(message.get("id"))
            if phrase:
                phrase.dropped = True
        elif kind == "flush":                             # reply "flushed" once all earlier work is done
            tag = message.get("tag")
            self._finals.put_nowait(("flush", tag if isinstance(tag, (str, int)) else None))
        elif kind == "clear":
            self.phrases.clear()
