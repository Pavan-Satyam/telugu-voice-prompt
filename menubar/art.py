"""Hand-drawn parts of the app window: the header art, the output cards, and the status dot.

Everything is drawn with AppKit (no image files), so it stays sharp at any size and needs no downloads.
All views are flipped: y grows downwards, like the layout in window.py.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import objc
from AppKit import (NSAttributedString, NSBezierPath, NSColor, NSCompositingOperationSourceOver, NSFont,
                    NSFontAttributeName, NSFontDescriptorSystemDesignSerif, NSForegroundColorAttributeName,
                    NSGradient, NSImage, NSMakeRect, NSView)

ICON = Path(__file__).resolve().parent / "bundle" / "AppIcon.icns"


def rgb(r: int, g: int, b: int, a: float = 1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r / 255, g / 255, b / 255, a)


GOLD = rgb(214, 168, 56)
GOLD_SOFT = rgb(232, 199, 120)
INK = rgb(23, 24, 29)                    # window background
TEXT = rgb(236, 234, 228)
MUTED = rgb(160, 158, 150)


def serif(size: float, weight: float = 0.4):
    base = NSFont.systemFontOfSize_weight_(size, weight)
    descriptor = base.fontDescriptor().fontDescriptorWithDesign_(NSFontDescriptorSystemDesignSerif)
    return (NSFont.fontWithDescriptor_size_(descriptor, size) if descriptor else None) or base


def telugu(size: float):
    return NSFont.fontWithName_size_("Kohinoor Telugu", size) or NSFont.systemFontOfSize_(size)


def draw_text(text: str, x: float, y: float, font, color) -> None:
    NSAttributedString.alloc().initWithString_attributes_(
        text, {NSFontAttributeName: font, NSForegroundColorAttributeName: color}).drawAtPoint_((x, y))


def draw_wrapped(text: str, rect, font, color) -> None:
    NSAttributedString.alloc().initWithString_attributes_(
        text, {NSFontAttributeName: font, NSForegroundColorAttributeName: color}).drawInRect_(rect)


def rounded(x: float, y: float, w: float, h: float, radius: float):
    return NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, y, w, h), radius, radius)


class FlippedView(NSView):
    """The window's background: top-down layout on a solid dark colour."""

    def isFlipped(self) -> bool:
        return True

    def drawRect_(self, _rect) -> None:
        INK.setFill()
        NSBezierPath.fillRect_(self.bounds())


class Line(NSView):
    """A hairline divider."""

    def drawRect_(self, _rect) -> None:
        rgb(255, 255, 255, 0.08).setFill()
        NSBezierPath.fillRect_(self.bounds())


class HeaderView(NSView):
    """Night-to-gold gradient, a voice drawn as golden waves, a Telugu watermark, the icon and the name."""

    def isFlipped(self) -> bool:
        return True

    def drawRect_(self, _rect) -> None:
        b = self.bounds()
        w, h = b.size.width, b.size.height
        NSGradient.alloc().initWithColors_([rgb(27, 24, 48), rgb(38, 31, 26), rgb(20, 20, 24)]).drawInRect_angle_(b, -12)
        draw_text("తెలుగు", w - 228, h - 136, telugu(86), rgb(255, 255, 255, 0.05))
        self._waves(w, h)
        if ICON.exists():
            NSImage.alloc().initWithContentsOfFile_(str(ICON)).drawInRect_fromRect_operation_fraction_respectFlipped_hints_(
                NSMakeRect(26, 38, 70, 70), NSMakeRect(0, 0, 0, 0), NSCompositingOperationSourceOver, 1.0, True, None)
        draw_text("Telugu Voice Prompt", 110, 40, serif(27, 0.5), TEXT)
        draw_text("Speak in Telugu. It's typed in any app.", 111, 78, NSFont.systemFontOfSize_weight_(13.5, 0.2),
                  GOLD_SOFT)
        rgb(255, 255, 255, 0.08).setFill()
        NSBezierPath.fillRect_(NSMakeRect(0, h - 1, w, 1))

    @objc.python_method
    def _waves(self, w: float, h: float) -> None:
        """Seven golden lines on the right, rising and falling like a spoken sentence, fading in from nothing."""
        mid, start = h - 24, 0.0                      # a band under the title, the full width of the window

        def loudness(x: float) -> float:             # three 'words'
            t = (x - start) / (w - start)
            bumps = (0.18, 0.006), (0.36, 0.01), (0.62, 0.012), (0.85, 0.008)
            return sum(math.exp(-((t - c) ** 2) / s) for c, s in bumps)

        for k in range(7):
            path = NSBezierPath.bezierPath()
            path.setLineWidth_(1.6 if k == 0 else 1.0)
            freq, phase, amp = 0.09 + k * 0.011, k * 0.9, 15 - k * 1.5
            for i, x in enumerate(range(int(start), int(w) + 4, 2)):
                y = mid + math.sin(x * freq + phase) * amp * loudness(x)
                (path.moveToPoint_ if i == 0 else path.lineToPoint_)((x, y))
            rgb(214, 168, 56, 0.8 - k * 0.1).setStroke()
            path.stroke()


class OptionCard(NSView):
    """One choice of what to type: a glyph, a title, one line of explanation. Click to pick it."""

    def initWithFrame_name_glyph_title_detail_(self, frame, name, glyph, title, detail):
        self = objc.super(OptionCard, self).initWithFrame_(frame)
        if self is None:
            return None
        self.name, self.glyph, self.title, self.detail = name, glyph, title, detail
        self.selected = False
        self.on_pick: Callable[[str], None] = lambda name: None
        return self

    def isFlipped(self) -> bool:
        return True

    def acceptsFirstMouse_(self, _event) -> bool:
        return True

    def mouseDown_(self, _event) -> None:
        self.on_pick(self.name)

    @objc.python_method
    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self.setNeedsDisplay_(True)

    def drawRect_(self, _rect) -> None:
        w, h = self.bounds().size.width, self.bounds().size.height
        shape = rounded(0.75, 0.75, w - 1.5, h - 1.5, 12)
        (rgb(214, 168, 56, 0.13) if self.selected else rgb(255, 255, 255, 0.045)).setFill()
        shape.fill()
        shape.setLineWidth_(1.5 if self.selected else 1.0)
        (GOLD if self.selected else rgb(255, 255, 255, 0.10)).setStroke()
        shape.stroke()
        glyph_font = telugu(24) if self.name == "telugu" else serif(22, 0.5)
        draw_text(self.glyph, 14, 8, glyph_font, GOLD if self.selected else MUTED)
        if self.selected:
            GOLD.setFill()
            NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(w - 22, 14, 8, 8)).fill()
        draw_text(self.title, 14, 44, NSFont.systemFontOfSize_weight_(14, 0.3), TEXT)
        draw_wrapped(self.detail, NSMakeRect(14, 64, w - 26, h - 66), NSFont.systemFontOfSize_(11.5), MUTED)


class Dot(NSView):
    """A small round light: green ready, grey asleep, amber loading, red stopped."""

    def initWithFrame_(self, frame):
        self = objc.super(Dot, self).initWithFrame_(frame)
        if self is None:
            return None
        self.color = MUTED
        return self

    def drawRect_(self, _rect) -> None:
        self.color.setFill()
        NSBezierPath.bezierPathWithOvalInRect_(self.bounds()).fill()
