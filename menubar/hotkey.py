"""What a press of the shortcut key means. Pure logic (no macOS calls) so it can be tested.

  hold the key (≥ 0.3 s)      → listen while held, release → type the English
  quick double-tap            → listen until the next tap → type a clean prompt (only if switched on)
  any other key while holding → cancel (the key was used as a normal modifier, e.g. ⌥E)
  Esc while listening         → cancel
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

HOLD_MIN_S = 0.30          # shorter than this is a tap, not a hold
DOUBLE_TAP_S = 0.40        # second tap must start within this after the first ends


@dataclass(frozen=True)
class Key:
    code: int              # macOS virtual key code
    device_mask: int       # bit in the event's modifier flags that is set while this exact key is down
    label: str


KEYS = {
    "right_option": Key(61, 0x40, "Right Option ⌥"),
    "right_command": Key(54, 0x10, "Right Command ⌘"),
}
ESCAPE = 53


class Action(str, Enum):
    START = "start"                  # open the mic (might still turn out to be a tap)
    FINISH = "finish"                # held long enough: translate and type
    CANCEL = "cancel"                # discard what was heard
    START_PROMPT = "start_prompt"    # double-tap: listen until the next tap
    FINISH_PROMPT = "finish_prompt"  # write the prompt and type it


class HotkeyLogic:
    def __init__(self, prompt_tap: bool = False) -> None:
        self.prompt_tap = prompt_tap          # off: a double-tap is just two taps, the key only translates
        self.state = "idle"
        self._down_at = 0.0
        self._tap_deadline = 0.0

    def down(self, t: float) -> list[Action]:
        if self.state == "tap_wait" and t <= self._tap_deadline:
            self.state = "prompt_pressing"
            return [Action.START_PROMPT]
        if self.state in ("idle", "tap_wait"):
            self.state, self._down_at = "holding", t
            return [Action.START]
        if self.state == "prompt":
            self.state = "release_wait"
            return [Action.FINISH_PROMPT]
        return []

    def up(self, t: float) -> list[Action]:
        if self.state == "holding":
            if t - self._down_at >= HOLD_MIN_S:
                self.state = "idle"
                return [Action.FINISH]
            if self.prompt_tap:
                self.state, self._tap_deadline = "tap_wait", t + DOUBLE_TAP_S
            else:
                self.state = "idle"
            return [Action.CANCEL]
        if self.state == "prompt_pressing":
            self.state = "prompt"
        elif self.state == "release_wait":
            self.state = "idle"
        return []

    def other_key(self, t: float) -> list[Action]:
        if self.state == "holding":
            self.state = "release_wait"
            return [Action.CANCEL]
        return []

    def escape(self, t: float) -> list[Action]:
        if self.state == "holding":
            self.state = "release_wait"
            return [Action.CANCEL]
        if self.state in ("prompt", "prompt_pressing"):
            self.state = "idle" if self.state == "prompt" else "release_wait"
            return [Action.CANCEL]
        return []

    def reset(self) -> None:
        self.state = "idle"
