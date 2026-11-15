"""Put text where the cursor is: copy it, press ⌘V for the user, then put their old clipboard back."""
from __future__ import annotations

import logging
from collections.abc import Callable

from AppKit import NSPasteboard, NSPasteboardItem, NSPasteboardTypeString
from ApplicationServices import AXIsProcessTrusted, AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt
from Quartz import (CGEventCreateKeyboardEvent, CGEventPost, CGEventSetFlags, CGEventSourceCreate,
                    kCGEventFlagMaskCommand, kCGEventSourceStateCombinedSessionState, kCGHIDEventTap)

log = logging.getLogger("menubar.typer")
KEY_V = 9
RESTORE_AFTER_S = 0.8          # the target app reads the clipboard within this time


def can_type(ask: bool = False) -> bool:
    """True when macOS allows this app to press keys for the user (Accessibility). ask=True shows the prompt."""
    if ask:
        return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True}))
    return bool(AXIsProcessTrusted())


def _snapshot(pb) -> list:
    items = []
    for item in pb.pasteboardItems() or []:
        copy = NSPasteboardItem.alloc().init()
        for kind in item.types():
            data = item.dataForType_(kind)
            if data is not None:
                copy.setData_forType_(data, kind)
        items.append(copy)
    return items


def _press_cmd_v() -> None:
    source = CGEventSourceCreate(kCGEventSourceStateCombinedSessionState)
    for is_down in (True, False):
        event = CGEventCreateKeyboardEvent(source, KEY_V, is_down)
        CGEventSetFlags(event, kCGEventFlagMaskCommand)
        CGEventPost(kCGHIDEventTap, event)


def make_paster(later: Callable[[float, Callable], None]) -> Callable[[str], bool]:
    def paste(text: str) -> bool:
        """Returns True if it was typed; False if it was only copied (no Accessibility permission)."""
        pb = NSPasteboard.generalPasteboard()
        saved = _snapshot(pb)
        pb.clearContents()
        pb.setString_forType_(text, NSPasteboardTypeString)
        if not can_type():
            return False                          # leave it on the clipboard so the user can paste
        ours = pb.changeCount()
        _press_cmd_v()

        def restore() -> None:
            if pb.changeCount() != ours:          # the user copied something new meanwhile: keep that
                return
            pb.clearContents()
            if saved:
                pb.writeObjects_(saved)
        later(RESTORE_AFTER_S, restore)
        return True
    return paste
