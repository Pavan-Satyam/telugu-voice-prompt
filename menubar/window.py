"""The app window: header art, how it works, three cards for what gets typed, settings, and a signed footer.

Opened when the app is started by hand, or from the menu ("Open Telugu Voice Prompt…").
The same choice also sits at the top of the menu-bar dropdown as a switch (see `switch_menu_view`).
"""
from __future__ import annotations

from collections.abc import Callable

import objc
from AppKit import (NSAppearance, NSApplication, NSBackingStoreBuffered, NSButton, NSFont, NSMakeRect,
                    NSPopUpButton, NSSegmentedControl, NSTextField, NSView, NSWindow, NSWindowStyleMaskClosable,
                    NSWindowStyleMaskFullSizeContentView, NSWindowStyleMaskMiniaturizable,
                    NSWindowStyleMaskTitled)
from Foundation import NSObject

from .art import MUTED, TEXT, Dot, FlippedView, HeaderView, Line, OptionCard, rgb
from .hotkey import KEYS
from .settings import OUTPUTS

SIGNATURE = "Made by PS"                                # kept small and quiet on purpose
ORDER = list(OUTPUTS)                                   # telugu, english, prompt: segment index → setting
SHORT = {"telugu": "తెలుగు  Telugu", "english": "English", "prompt": "English prompt"}
CARDS = {                                               # glyph, title, one line of explanation
    "telugu": ("అ", "Telugu", "Exactly as you said it, in Telugu script. Fastest."),
    "english": ("Aa", "English", "A plain, natural translation. About a second."),
    "prompt": ("✦", "English prompt", "A clear request, ready for ChatGPT, Claude or VS Code."),
}
WIDTH, PAD, GAP = 580, 26, 12
HEADER_H, CARD_H = 156, 120
SELECT_ONE = 0                                          # NSSegmentSwitchTrackingSelectOne
BUTTON_SWITCH = 3                                       # NSButtonTypeSwitch (checkbox)
HIDDEN_TITLE = 1                                        # NSWindowTitleHidden
STATUS_COLORS = (("not running", rgb(224, 90, 80)), ("loading", rgb(230, 170, 60)),
                 ("asleep", rgb(150, 150, 150)), ("ready", rgb(90, 200, 120)))


def output_switch(selected: str, target, action: str, width: float) -> NSSegmentedControl:
    switch = NSSegmentedControl.segmentedControlWithLabels_trackingMode_target_action_(
        [SHORT[name] for name in ORDER], SELECT_ONE, target, action)
    switch.setSelectedSegment_(ORDER.index(selected))
    switch.setFrame_(NSMakeRect(0, 0, width, 28))
    for i in range(len(ORDER)):
        switch.setWidth_forSegment_((width - 8) / len(ORDER), i)
    return switch


def switch_menu_view(selected: str, target, action: str) -> NSView:
    """The switch, sized for the top of the menu-bar dropdown."""
    view = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, 370, 40))
    switch = output_switch(selected, target, action, 342)
    switch.setFrameOrigin_((14, 6))
    view.addSubview_(switch)
    return view


def _label(text: str, font, color) -> NSTextField:
    field = NSTextField.labelWithString_(text)
    field.setFont_(font)
    field.setTextColor_(color)
    return field


def _caps(text: str) -> NSTextField:
    return _label(text.upper(), NSFont.systemFontOfSize_weight_(10.5, 0.4), rgb(214, 168, 56, 0.9))


def _at(view, x: float, y: float, w: float, h: float):
    view.setFrame_(NSMakeRect(x, y, w, h))
    return view


class AppWindow(NSObject):
    """Callbacks: on_settings(new_settings), on_login(on)."""

    def initWithSettings_(self, settings: dict):
        self = objc.super(AppWindow, self).init()
        if self is None:
            return None
        self.settings = settings
        self.languages: list[dict] = []
        self.on_settings: Callable[[dict], None] = lambda s: None
        self.on_login: Callable[[bool], None] = lambda on: None
        self._build()
        return self

    # ---------- layout (top-down) ----------
    @objc.python_method
    def _build(self) -> None:
        root = FlippedView.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, 600))
        root.addSubview_(HeaderView.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, HEADER_H)))
        y = self._how_it_works(root, HEADER_H + 20)
        y = self._cards(root, y)
        y = self._settings(root, y)
        height = self._footer(root, y)

        style = (NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable
                 | NSWindowStyleMaskFullSizeContentView)
        window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, WIDTH, height), style, NSBackingStoreBuffered, False)
        window.setTitle_("Telugu Voice Prompt")
        window.setTitleVisibility_(HIDDEN_TITLE)
        window.setTitlebarAppearsTransparent_(True)
        window.setMovableByWindowBackground_(True)
        window.setAppearance_(NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua"))
        window.setReleasedWhenClosed_(False)
        root.setFrame_(NSMakeRect(0, 0, WIDTH, height))
        window.setContentView_(root)
        window.center()
        self.window = window

    @objc.python_method
    def _how_it_works(self, root, y: float) -> float:
        root.addSubview_(_at(_caps("How it works"), PAD, y, WIDTH - 2 * PAD, 14))
        self.steps = _at(_label("", NSFont.systemFontOfSize_(13), TEXT), PAD, y + 20, WIDTH - 2 * PAD, 18)
        root.addSubview_(self.steps)
        return y + 58

    @objc.python_method
    def _cards(self, root, y: float) -> float:
        root.addSubview_(_at(_caps("When I let go, type"), PAD, y, WIDTH - 2 * PAD, 14))
        y += 22
        card_w = (WIDTH - 2 * PAD - 2 * GAP) / 3
        self.cards = {}
        for i, name in enumerate(ORDER):
            card = OptionCard.alloc().initWithFrame_name_glyph_title_detail_(
                NSMakeRect(PAD + i * (card_w + GAP), y, card_w, CARD_H), name, *CARDS[name])
            card.on_pick = self._picked
            self.cards[name] = card
            root.addSubview_(card)
        return y + CARD_H + 26

    @objc.python_method
    def _settings(self, root, y: float) -> float:
        root.addSubview_(_at(_caps("Settings"), PAD, y, WIDTH - 2 * PAD, 14))
        y += 24
        self.lang = self._popup("languageChanged:")
        y = self._row(root, "I speak", self.lang, y)
        self.key = self._popup("keyChanged:")
        self.key.addItemsWithTitles_([k.label for k in KEYS.values()])
        y = self._row(root, "Shortcut key", self.key, y)
        self.login = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, 10, 22))
        self.login.setButtonType_(BUTTON_SWITCH)
        self.login.setTitle_("Start when I log in")
        self.login.setTarget_(self)
        self.login.setAction_("loginChanged:")
        root.addSubview_(_at(self.login, PAD + 128, y + 2, 250, 22))
        return y + 44

    @objc.python_method
    def _footer(self, root, y: float) -> float:
        root.addSubview_(Line.alloc().initWithFrame_(NSMakeRect(0, y, WIDTH, 1)))
        y += 14
        self.dot = Dot.alloc().initWithFrame_(NSMakeRect(PAD, y + 13, 8, 8))
        root.addSubview_(self.dot)
        self.status = _at(_label("", NSFont.systemFontOfSize_(12), MUTED), PAD + 16, y + 9, 240, 16)
        root.addSubview_(self.status)
        made = _label(SIGNATURE, NSFont.systemFontOfSize_(11), MUTED)
        made.sizeToFit()
        made_w = made.frame().size.width
        root.addSubview_(_at(made, WIDTH - PAD - made_w, y + 9, made_w, 15))
        return y + 34 + 16

    @objc.python_method
    def _popup(self, action: str) -> NSPopUpButton:
        popup = NSPopUpButton.alloc().initWithFrame_pullsDown_(NSMakeRect(0, 0, 10, 26), False)
        popup.setTarget_(self)
        popup.setAction_(action)
        return popup

    @staticmethod
    @objc.python_method
    def _row(root, caption: str, control, y: float) -> float:
        root.addSubview_(_at(_label(caption, NSFont.systemFontOfSize_(13), TEXT), PAD, y + 4, 124, 18))
        root.addSubview_(_at(control, PAD + 128, y, 250, 26))
        return y + 36

    # ---------- public ----------
    @objc.python_method
    def sync(self, settings: dict, languages: list[dict], login_on: bool, status_line: str) -> None:
        """Show the current settings (called whenever they change, from the menu or here)."""
        self.settings, self.languages = settings, languages
        key = KEYS[settings["key"]].label
        self.steps.setStringValue_(f"①  Hold {key}      ②  Speak      ③  Let go: it's typed where your cursor is")
        for name, card in self.cards.items():
            card.set_selected(name == settings["output"])
        self.lang.removeAllItems()
        self.lang.addItemsWithTitles_([lang["name"] for lang in languages])
        codes = [lang["code"] for lang in languages]
        if settings["lang"] in codes:
            self.lang.selectItemAtIndex_(codes.index(settings["lang"]))
        self.key.selectItemAtIndex_(list(KEYS).index(settings["key"]))
        self.login.setState_(1 if login_on else 0)
        self.status.setStringValue_(status_line)
        self.dot.color = next((c for word, c in STATUS_COLORS if word in status_line), MUTED)
        self.dot.setNeedsDisplay_(True)

    @objc.python_method
    def show(self) -> None:
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)

    # ---------- controls ----------
    @objc.python_method
    def _picked(self, name: str) -> None:
        self.on_settings({**self.settings, "output": name})

    @objc.IBAction
    def languageChanged_(self, sender) -> None:
        index = sender.indexOfSelectedItem()
        if 0 <= index < len(self.languages):
            self.on_settings({**self.settings, "lang": self.languages[index]["code"]})

    @objc.IBAction
    def keyChanged_(self, sender) -> None:
        self.on_settings({**self.settings, "key": list(KEYS)[sender.indexOfSelectedItem()]})

    @objc.IBAction
    def loginChanged_(self, sender) -> None:
        self.on_login(bool(sender.state()))
