"""Menu-bar app logic that needs no macOS UI: the shortcut key, audio framing, settings, the controller."""
import tempfile
import unittest
from pathlib import Path

import numpy as np

from menubar import settings as store
from menubar.audio import FRAME, Framer, Resampler
from menubar.controller import Controller
from menubar.hotkey import DOUBLE_TAP_S, HOLD_MIN_S, Action, HotkeyLogic


class HotkeyTest(unittest.TestCase):
    def test_hold_then_release_finishes(self):
        k = HotkeyLogic()
        self.assertEqual(k.down(0.0), [Action.START])
        self.assertEqual(k.up(HOLD_MIN_S + 0.5), [Action.FINISH])
        self.assertEqual(k.state, "idle")

    def test_short_tap_cancels(self):
        k = HotkeyLogic()
        k.down(0.0)
        self.assertEqual(k.up(0.1), [Action.CANCEL])

    def test_double_tap_starts_prompt_and_next_tap_finishes(self):
        k = HotkeyLogic(prompt_tap=True)
        k.down(0.0); k.up(0.1)
        self.assertEqual(k.down(0.1 + DOUBLE_TAP_S / 2), [Action.START_PROMPT])
        self.assertEqual(k.up(0.4), [])                  # releasing the second tap keeps listening
        self.assertEqual(k.down(5.0), [Action.FINISH_PROMPT])
        self.assertEqual(k.up(5.1), [])
        self.assertEqual(k.state, "idle")

    def test_double_tap_only_translates_when_prompt_tap_is_off(self):
        k = HotkeyLogic()                                # the default: the key only ever translates
        k.down(0.0); k.up(0.1)
        self.assertEqual(k.down(0.1 + DOUBLE_TAP_S / 2), [Action.START])
        self.assertEqual(k.up(1.0), [Action.FINISH])

    def test_slow_second_tap_is_a_new_hold(self):
        k = HotkeyLogic()
        k.down(0.0); k.up(0.1)
        self.assertEqual(k.down(0.1 + DOUBLE_TAP_S + 0.2), [Action.START])

    def test_key_used_as_modifier_cancels(self):
        k = HotkeyLogic()
        k.down(0.0)
        self.assertEqual(k.other_key(0.2), [Action.CANCEL])
        self.assertEqual(k.up(1.0), [])                  # its release does nothing
        self.assertEqual(k.state, "idle")

    def test_escape_cancels_prompt_mode(self):
        k = HotkeyLogic(prompt_tap=True)
        k.down(0.0); k.up(0.1); k.down(0.2); k.up(0.3)
        self.assertEqual(k.escape(2.0), [Action.CANCEL])
        self.assertEqual(k.state, "idle")


class AudioTest(unittest.TestCase):
    def test_framer_emits_whole_int16_frames_with_loudness(self):
        got = []
        f = Framer(lambda pcm, level: got.append((pcm, level)))
        f.push(np.full(FRAME + 100, 0.5, dtype=np.float32))
        self.assertEqual(len(got), 1)
        self.assertEqual(len(got[0][0]), FRAME * 2)
        self.assertAlmostEqual(got[0][1], 0.5, places=3)
        f.push(np.zeros(FRAME - 100, dtype=np.float32))
        self.assertEqual(len(got), 2)

    def test_resampler_keeps_duration_and_pitch(self):
        rate = 48000
        t = np.arange(rate) / rate                       # one second of a 440 Hz tone, in odd-sized blocks
        tone = np.sin(2 * np.pi * 440 * t).astype(np.float32)
        r = Resampler(rate)
        out = np.concatenate([r.process(tone[i:i + 997]) for i in range(0, rate, 997)])
        self.assertLess(abs(len(out) - 16000), 4)
        spectrum = np.abs(np.fft.rfft(out[:16000]))
        self.assertLess(abs(int(np.argmax(spectrum)) - 440), 2)


class SettingsTest(unittest.TestCase):
    def test_bad_values_fall_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.json"
            path.write_text('{"key": "caps_lock", "lang": 5}')
            self.assertEqual(store.load(path), store.DEFAULTS)
            saved = store.save({"key": "right_command", "lang": "hi", "extra": 1}, path)
            self.assertEqual(saved, {"key": "right_command", "lang": "hi", "output": "english"})
            self.assertEqual(store.load(path), saved)
            self.assertEqual(store.save({**saved, "output": "telugu"}, path)["output"], "telugu")
            self.assertEqual(store.save({**saved, "output": "french"}, path)["output"], "english")


class FakeEngine:
    def __init__(self):
        self.sent, self.audio = [], 0

    def wake(self):
        pass

    def send(self, m):
        self.sent.append(m)
        return True

    def send_audio(self, pcm):
        self.audio += 1
        return True


class FakeMic:
    def __init__(self, on_frame):
        self.on_frame, self.open = on_frame, False

    def start(self):
        self.open = True

    def stop(self):
        self.open = False


class FakeHUD:
    def __init__(self):
        self.status, self.text = "", ("", "")

    def show(self, s): self.status = s
    def set_status(self, s): self.status = s
    def set_text(self, n, e): self.text = (n, e)
    def set_level(self, x): pass
    def hide_after(self, s): pass


def make(output="english"):
    engine, hud, typed = FakeEngine(), FakeHUD(), []
    c = Controller(engine, FakeMic, hud, lambda t: typed.append(t) or True,
                   dispatch=lambda fn, *a: fn(*a), later=lambda s, fn: None,
                   settings={"lang": "te", "output": output})
    return c, engine, hud, typed


class ControllerTest(unittest.TestCase):
    def test_translate_flow_types_english_in_phrase_order(self):
        c, engine, hud, typed = make()
        c.handle(Action.START)
        self.assertTrue(c.mic.open)
        self.assertEqual(engine.sent[0]["auto_compose"], False)
        c.handle(Action.FINISH)
        self.assertFalse(c.mic.open)
        tag = engine.sent[-1]["tag"]
        for m in ({"type": "final", "id": 2, "text": "రెండు"}, {"type": "en_done", "id": 2, "text": "Two."},
                  {"type": "final", "id": 1, "text": "ఒకటి"}, {"type": "en_done", "id": 1, "text": "One."},
                  {"type": "flushed", "tag": tag - 1}):          # an old flush must not finish this one
            c.on_event(m)
        self.assertEqual(typed, [])
        c.on_event({"type": "flushed", "tag": tag})
        self.assertEqual(typed, ["One. Two."])
        self.assertEqual(c.state, "idle")
        self.assertEqual(hud.status, "Typed ✓")

    def test_telugu_output_types_what_was_said_without_translating(self):
        c, engine, hud, typed = make("telugu")
        c.handle(Action.START)
        self.assertEqual((engine.sent[0]["translate"], engine.sent[0]["auto_compose"]), (False, False))
        c.handle(Action.FINISH)
        for m in ({"type": "final", "id": 2, "text": "రెండు"}, {"type": "final", "id": 1, "text": "ఒకటి"},
                  {"type": "flushed", "tag": engine.sent[-1]["tag"]}):
            c.on_event(m)
        self.assertEqual(typed, ["ఒకటి రెండు"])

    def test_prompt_output_on_a_plain_hold(self):
        c, engine, hud, typed = make("prompt")
        c.handle(Action.START)
        self.assertEqual((engine.sent[0]["translate"], engine.sent[0]["auto_compose"]), (True, True))
        c.handle(Action.FINISH)
        c.on_event({"type": "en_done", "id": 1, "text": "Fix the bug."})
        c.on_event({"type": "prompt_done", "text": "Please fix the bug."})
        c.on_event({"type": "flushed", "tag": engine.sent[-1]["tag"]})
        self.assertEqual(typed, ["Please fix the bug."])

    def test_prompt_flow_types_the_prompt(self):
        c, engine, hud, typed = make()
        c.handle(Action.START_PROMPT)
        self.assertEqual(engine.sent[0]["auto_compose"], True)
        c.handle(Action.FINISH_PROMPT)
        c.on_event({"type": "en_done", "id": 1, "text": "Fix the bug."})
        c.on_event({"type": "prompt_done", "text": "Please fix the bug in this function."})
        c.on_event({"type": "flushed", "tag": engine.sent[-1]["tag"]})
        self.assertEqual(typed, ["Please fix the bug in this function."])

    def test_cancel_types_nothing_and_turns_off_compose(self):
        c, engine, hud, typed = make()
        c.handle(Action.START_PROMPT)
        c.handle(Action.CANCEL)
        kinds = [m["type"] for m in engine.sent]
        self.assertEqual(kinds[-3:], ["config", "stop", "clear"])
        self.assertFalse(engine.sent[-3]["auto_compose"])
        self.assertEqual((c.state, typed), ("idle", []))

    def test_nothing_heard_types_nothing(self):
        c, engine, hud, typed = make()
        c.handle(Action.START); c.handle(Action.FINISH)
        c.on_event({"type": "flushed", "tag": engine.sent[-1]["tag"]})
        self.assertEqual(typed, [])
        self.assertEqual(hud.status, "Didn't catch anything.")

    def test_silent_microphone_is_reported(self):
        c, engine, hud, typed = make()
        c.handle(Action.START)
        for _ in range(60):                               # ~1.9 s of exact zeros
            c.mic.on_frame(b"\0\0" * 512, 0.0)
        self.assertIn("blocked", hud.status)
        self.assertEqual(engine.audio, 60)


if __name__ == "__main__":
    unittest.main()
