"""One dictation at a time: key actions + engine messages → microphone, floating strip, typed text.

No macOS calls here (they are passed in), so the whole flow can be tested with a recorded clip.
All methods run on the main thread; audio frames arrive on the audio thread and only touch the engine.
"""
from __future__ import annotations

import itertools
import logging
from collections.abc import Callable
from typing import Protocol

from .hotkey import Action

log = logging.getLogger("menubar.controller")
FINISH_TIMEOUT_S = 60          # give up waiting for the engine after this
SILENT_MIC_S = 1.5             # this long of exact zeros = macOS is blocking the microphone
FRAME_S = 0.032
DONE_SHOW_S = 1.4
LISTENING = {"telugu": "Listening… let go to type it in Telugu",
             "english": "Listening… let go to type the English",
             "prompt": "Listening… let go to type an English prompt"}
WORKING = {"telugu": "Writing it down…", "english": "Translating…", "prompt": "Writing the prompt…"}


class HUD(Protocol):
    def show(self, status: str) -> None: ...
    def set_status(self, status: str) -> None: ...
    def set_text(self, native: str, english: str) -> None: ...
    def set_level(self, level: float) -> None: ...
    def hide_after(self, seconds: float) -> None: ...


class Controller:
    def __init__(self, engine, make_mic: Callable, hud: HUD, paste: Callable[[str], bool],
                 dispatch: Callable, later: Callable[[float, Callable], None], settings: dict) -> None:
        self.engine, self.hud, self.paste = engine, hud, paste
        self.dispatch, self.later = dispatch, later
        self.settings = settings
        self.mic = make_mic(self._on_frame)
        self.state = "idle"                       # idle → listening → finishing → idle
        self.mode = "english"                    # telugu | english | prompt
        self.last_result = ""
        self.on_change: Callable[[], None] = lambda: None   # menu-bar icon follows the state
        self._tags = itertools.count(1)
        self._tag = 0
        self._reset_texts()

    def _reset_texts(self) -> None:
        self._native: dict[int, str] = {}
        self._english: dict[int, str] = {}
        self._prompt = ""
        self._errors: list[str] = []
        self._zero_frames = 0
        self._frames = 0

    def _set_state(self, state: str) -> None:
        self.state = state
        self.on_change()

    # ---------- key actions ----------
    def handle(self, action: Action) -> None:
        log.info("key: %s (state %s)", action.value, self.state)
        if action is Action.START:
            self._begin(self.settings.get("output", "english"))
        elif action is Action.START_PROMPT:
            self._begin("prompt")
        elif action is Action.CANCEL:
            self._cancel()
        elif action in (Action.FINISH, Action.FINISH_PROMPT):
            self._finish()

    def _begin(self, mode: str) -> None:
        if self.state == "finishing":
            self.hud.show("Still writing the last one…")
            return
        if self.state == "listening":
            self._cancel(quiet=True)
        self.mode = mode
        self._reset_texts()
        self.engine.wake()
        ok = self.engine.send({"type": "config", "lang": self.settings.get("lang", "te"), "online": False,
                               "auto_compose": mode == "prompt", "translate": mode != "telugu",
                               "style": "prompt"})
        if not ok:
            self.hud.show("The engine isn't running. Open the menu → Start the engine.")
            self.hud.hide_after(3)
            return
        self.engine.send({"type": "clear"})
        try:
            self.mic.start()
        except Exception as e:
            log.exception("microphone failed")
            self.hud.show(f"Couldn't open the microphone ({type(e).__name__}).")
            self.hud.hide_after(3)
            return
        self._set_state("listening")
        self.hud.show(LISTENING.get(mode, LISTENING["english"]))

    def _cancel(self, quiet: bool = False) -> None:
        if self.state != "listening":
            return
        self.mic.stop()
        self.engine.send({"type": "config", "auto_compose": False})
        self.engine.send({"type": "stop"})
        self.engine.send({"type": "clear"})
        self._set_state("idle")
        if not quiet:
            self.hud.hide_after(0)

    def _finish(self) -> None:
        if self.state != "listening":
            return
        self.mic.stop()
        self._tag = next(self._tags)
        self.engine.send({"type": "stop"})
        self.engine.send({"type": "flush", "tag": self._tag})
        self._set_state("finishing")
        self.hud.set_status(WORKING.get(self.mode, WORKING["english"]))
        tag = self._tag
        self.later(FINISH_TIMEOUT_S, lambda: self._timeout(tag))

    def _timeout(self, tag: int) -> None:
        if self.state == "finishing" and self._tag == tag:
            self._set_state("idle")
            self.hud.set_status("The engine took too long. Nothing was typed.")
            self.hud.hide_after(3)

    # ---------- audio (audio thread) ----------
    def _on_frame(self, pcm: bytes, level: float) -> None:
        self.engine.send_audio(pcm)
        self.dispatch(self._on_level, level)

    def _on_level(self, level: float) -> None:
        if self.state != "listening":
            return
        self._frames += 1
        self._zero_frames = self._zero_frames + 1 if level == 0.0 else 0
        if self._zero_frames * FRAME_S >= SILENT_MIC_S and self._zero_frames == self._frames:
            self.hud.set_status("The microphone is blocked: System Settings → Privacy & Security → Microphone")
        self.hud.set_level(level)

    # ---------- engine messages (main thread) ----------
    def on_event(self, m: dict) -> None:
        kind = m.get("type")
        pid = m.get("id")
        if kind in ("partial", "final") and pid is not None:
            self._native = {**self._native, pid: m.get("text", "")}
        elif kind == "en_delta" and pid is not None:
            self._english = {**self._english, pid: self._english.get(pid, "") + m.get("text", "")}
        elif kind == "en_done" and pid is not None:
            self._english = {**self._english, pid: m.get("text", "")}
        elif kind in ("en_error", "prompt_error", "error"):
            self._errors = [*self._errors, m.get("message", "Something went wrong")]
        elif kind == "prompt_start":
            self._prompt = ""
        elif kind == "prompt_delta":
            self._prompt += m.get("text", "")
        elif kind == "prompt_done":
            self._prompt = m.get("text", "")
        elif kind == "flushed" and m.get("tag") == self._tag and self.state == "finishing":
            self._complete()
            return
        elif kind == "disconnected" and self.state != "idle":
            self.mic.stop()
            self._set_state("idle")
            self.hud.set_status("Lost the engine. Nothing was typed.")
            self.hud.hide_after(3)
            return
        if self.state != "idle":
            self._render()

    def _joined(self, parts: dict[int, str]) -> str:
        return " ".join(t.strip() for _, t in sorted(parts.items()) if t.strip())

    def _render(self) -> None:
        if self.mode == "telugu":
            english = ""
        else:
            english = self._prompt if (self.mode == "prompt" and self._prompt) else self._joined(self._english)
        self.hud.set_text(self._joined(self._native), english)

    def result(self) -> str:
        if self.mode == "telugu":
            return self._joined(self._native)
        return self._prompt.strip() if self.mode == "prompt" else self._joined(self._english)

    def _complete(self) -> None:
        self._set_state("idle")
        text = self.result()
        if not text:
            log.info("%s done: nothing to type (%s)", self.mode, self._errors[-1] if self._errors else "nothing heard")
            self.hud.set_status(self._errors[-1] if self._errors else "Didn't catch anything.")
            self.hud.hide_after(2.5)
            return
        self.last_result = text
        typed = self.paste(text)
        log.info("%s done: %d characters, typed=%s", self.mode, len(text), typed)
        self.hud.set_status("Typed ✓" if typed else "Copied — press ⌘V to paste (allow Accessibility to type it for you)")
        self.hud.hide_after(DONE_SHOW_S if typed else 4)
