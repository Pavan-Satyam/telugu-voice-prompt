"""End-to-end test of the menu-bar app's logic against the running engine, without a microphone or keyboard.

Uses the real Controller and EngineClient; recorded clips play in real time in place of the microphone, key
presses are simulated, and the floating strip and typing are replaced by recorders.
    .venv-menubar/bin/python bench/menubar_e2e.py
"""
import queue
import sys
import threading
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))
from clips import load_mono_16k as load  # noqa: E402
from menubar.audio import FRAME, Framer  # noqa: E402
from menubar.controller import Controller  # noqa: E402
from menubar.engine import EngineClient  # noqa: E402
from menubar.hotkey import Action  # noqa: E402

CLIPS = sorted((ROOT / "bench" / "audio").glob("*.aiff"))
calls: queue.Queue = queue.Queue()


class FileMic:
    """Plays queued clips in real time, then silence, while 'open'."""
    clips: list[np.ndarray] = []

    def __init__(self, on_frame):
        self.framer, self._run = Framer(on_frame), False

    def start(self):
        self._run = True
        threading.Thread(target=self._play, daemon=True).start()

    def _play(self):
        audio = np.concatenate([np.zeros(4000, np.float32)] + [
            np.concatenate([c, np.zeros(16000, np.float32)]) for c in FileMic.clips])
        for i in range(0, len(audio), FRAME):
            if not self._run:
                return
            self.framer.push(audio[i:i + FRAME])
            time.sleep(FRAME / 16000)
        while self._run:                                 # silence until the key is released
            self.framer.push(np.zeros(FRAME, np.float32))
            time.sleep(FRAME / 16000)

    def stop(self):
        self._run = False


class RecordingHUD:
    def __init__(self):
        self.updates = 0
        self.status = ""

    def show(self, s): self.status = s
    def set_status(self, s): self.status = s
    def set_text(self, n, e): self.updates += 1
    def set_level(self, x): pass
    def hide_after(self, s): pass


def pump_until(cond, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            fn, args = calls.get(timeout=0.05)
            fn(*args)
        except queue.Empty:
            pass
        if cond():
            return True
    return False


def run(mode: str, clips: list[np.ndarray], c: Controller, typed: list) -> None:
    FileMic.clips = clips
    talk_s = 0.25 + sum(len(x) / 16000 + 1.0 for x in clips)
    before = len(typed)
    c.handle(Action.START_PROMPT if mode == "prompt" else Action.START)
    pump_until(lambda: False, talk_s)                    # "speaking", holding the key
    released = time.monotonic()
    c.handle(Action.FINISH_PROMPT if mode == "prompt" else Action.FINISH)
    ok = pump_until(lambda: len(typed) > before, 60)
    waited = time.monotonic() - released
    print(f"\n[{mode}] {len(clips)} clip(s), {talk_s:.1f}s of talking → typed after release: {waited:.2f}s"
          f"  (live updates: {c.hud.updates})")
    print("   ", typed[-1] if ok else f"NOTHING TYPED — status: {c.hud.status}")


def main():
    engine_status = EngineClient(lambda m: None).status()
    print("engine before:", engine_status and (engine_status["speech"], engine_status["llm"]))
    typed: list[str] = []
    hud = RecordingHUD()
    engine = EngineClient(lambda m: calls.put((c.on_event, (m,))))
    c = Controller(engine, FileMic, hud, lambda t: typed.append(t) or True,
                   dispatch=lambda fn, *a: calls.put((fn, a)),
                   later=lambda s, fn: threading.Timer(s, lambda: calls.put((fn, ()))).start(),
                   settings={"lang": "te"})
    assert engine.connect(), "engine not reachable on 127.0.0.1:8020"
    clips = [load(p) for p in CLIPS]
    run("translate", clips[:1], c, typed)
    run("translate", clips[1:2], c, typed)
    run("prompt", clips[2:4], c, typed)
    engine.close()


if __name__ == "__main__":
    main()
