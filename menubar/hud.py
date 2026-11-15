"""The floating strip at the top of the screen: status, a loudness bar, your words and the English.

It never takes focus (so typing still goes to your app) and ignores the mouse.
"""
from __future__ import annotations

from AppKit import (NSBackingStoreBuffered, NSColor, NSFont, NSLevelIndicator, NSMakeRect, NSPanel, NSScreen,
                    NSStatusWindowLevel, NSTextField, NSVisualEffectView,
                    NSWindowCollectionBehaviorCanJoinAllSpaces, NSWindowCollectionBehaviorFullScreenAuxiliary,
                    NSWindowCollectionBehaviorStationary, NSWindowStyleMaskBorderless,
                    NSWindowStyleMaskNonactivatingPanel)
from PyObjCTools import AppHelper

WIDTH = 620
PAD = 16
GAP = 6
MAX_CHARS = 420                # show the end of long text; the strip should stay small
TOP_MARGIN = 10
MATERIAL_HUD = 13              # NSVisualEffectMaterialHUDWindow
BLEND_BEHIND = 0
STATE_ACTIVE = 1
LEVEL_CONTINUOUS = 1           # NSLevelIndicatorStyleContinuousCapacity


def _font(names: tuple[str, ...], size: float, weight: float = 0.0):
    for name in names:
        font = NSFont.fontWithName_size_(name, size)
        if font is not None:
            return font
    return NSFont.systemFontOfSize_weight_(size, weight)


def _label(font, color, wrap: bool):
    field = NSTextField.wrappingLabelWithString_("") if wrap else NSTextField.labelWithString_("")
    field.setFont_(font)
    field.setTextColor_(color)
    field.setSelectable_(False)
    return field


def _tail(text: str) -> str:
    return text if len(text) <= MAX_CHARS else "…" + text[-MAX_CHARS:]


class HUD:
    def __init__(self) -> None:
        style = NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel
        panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, WIDTH, 80), style, NSBackingStoreBuffered, False)
        panel.setFloatingPanel_(True)
        panel.setLevel_(NSStatusWindowLevel)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setIgnoresMouseEvents_(True)
        panel.setHidesOnDeactivate_(False)
        panel.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | NSWindowCollectionBehaviorFullScreenAuxiliary
                                     | NSWindowCollectionBehaviorStationary)
        backdrop = NSVisualEffectView.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, 80))
        backdrop.setMaterial_(MATERIAL_HUD)
        backdrop.setBlendingMode_(BLEND_BEHIND)
        backdrop.setState_(STATE_ACTIVE)
        backdrop.setWantsLayer_(True)
        backdrop.layer().setCornerRadius_(14)
        backdrop.layer().setMasksToBounds_(True)
        panel.setContentView_(backdrop)

        self.status = _label(NSFont.systemFontOfSize_weight_(12.5, 0.3), NSColor.secondaryLabelColor(), False)
        self.native = _label(_font(("Kohinoor Telugu", "Noto Sans Telugu"), 17), NSColor.labelColor(), True)
        self.english = _label(NSFont.systemFontOfSize_weight_(15.5, 0.0), NSColor.systemTealColor(), True)
        self.meter = NSLevelIndicator.alloc().initWithFrame_(NSMakeRect(0, 0, 120, 8))
        self.meter.setLevelIndicatorStyle_(LEVEL_CONTINUOUS)
        self.meter.setMinValue_(0)
        self.meter.setMaxValue_(1)
        self.meter.setWarningValue_(2)
        self.meter.setCriticalValue_(2)
        for view in (self.status, self.meter, self.native, self.english):
            backdrop.addSubview_(view)
        self.panel, self.backdrop = panel, backdrop
        self._hide_token = 0
        self._layout()

    # ---------- public ----------
    def show(self, status: str) -> None:
        self._hide_token += 1                     # cancels any pending hide
        self.status.setStringValue_(status)
        self.native.setStringValue_("")
        self.english.setStringValue_("")
        self.meter.setDoubleValue_(0)
        self.meter.setHidden_(False)
        self._layout()
        self.panel.orderFrontRegardless()

    def set_status(self, status: str) -> None:
        self._hide_token += 1
        self.status.setStringValue_(status)
        self.meter.setHidden_(True)
        self._layout()
        self.panel.orderFrontRegardless()

    def set_text(self, native: str, english: str) -> None:
        self.native.setStringValue_(_tail(native))
        self.english.setStringValue_(_tail(english))
        self._layout()

    def set_level(self, level: float) -> None:
        self.meter.setDoubleValue_(min(1.0, level * 6))   # speech is usually 0.02–0.15 RMS

    def hide_after(self, seconds: float) -> None:
        self._hide_token += 1
        token = self._hide_token

        def hide() -> None:
            if token == self._hide_token:
                self.panel.orderOut_(None)
        if seconds <= 0:
            hide()
        else:
            AppHelper.callLater(seconds, hide)

    # ---------- layout ----------
    def _fit(self, field, width: float) -> float:
        if not field.stringValue():
            return 0.0
        return float(field.cell().cellSizeForBounds_(NSMakeRect(0, 0, width, 10_000)).height)

    def _layout(self) -> None:
        inner = WIDTH - 2 * PAD
        heights = [18.0, self._fit(self.native, inner), self._fit(self.english, inner)]
        total = PAD * 2 + sum(heights) + GAP * sum(1 for h in heights[1:] if h)
        y = total - PAD
        y -= heights[0]
        self.status.setFrame_(NSMakeRect(PAD, y, inner - 140, heights[0]))
        self.meter.setFrame_(NSMakeRect(WIDTH - PAD - 120, y + 5, 120, 8))
        for field, h in zip((self.native, self.english), heights[1:]):
            if h:
                y -= GAP + h
                field.setFrame_(NSMakeRect(PAD, y, inner, h))
            field.setHidden_(not h)
        screen = NSScreen.mainScreen() or NSScreen.screens()[0]
        visible = screen.visibleFrame()
        x = visible.origin.x + (visible.size.width - WIDTH) / 2
        top = visible.origin.y + visible.size.height - TOP_MARGIN
        self.panel.setFrame_display_(NSMakeRect(x, top - total, WIDTH, total), True)
        self.backdrop.setFrame_(NSMakeRect(0, 0, WIDTH, total))
