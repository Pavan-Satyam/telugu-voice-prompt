"""Telugu Voice Prompt in the menu bar: hold a key anywhere, speak, and the English is typed where you are.

Runs as a menu-bar-only app (no Dock icon). The engine (speech + language model) is the local server in
this folder; this app starts it if it isn't running.
"""
from __future__ import annotations

import logging
import os
import plistlib
import threading
import time
import webbrowser
from pathlib import Path

import objc
from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSColor, NSEvent,
                    NSEventMaskFlagsChanged, NSEventMaskKeyDown, NSEventTypeFlagsChanged, NSImage, NSMenu,
                    NSMenuItem, NSStatusBar, NSVariableStatusItemLength)
from Foundation import NSDistributedNotificationCenter, NSObject, NSTimer
from PyObjCTools import AppHelper

from . import settings as settings_store
from .audio import Mic
from .controller import Controller
from .engine import ROOT, EngineClient
from .hotkey import ESCAPE, KEYS, HotkeyLogic
from .hud import HUD
from .typer import can_type, make_paster
from .window import ORDER, AppWindow, switch_menu_view

log = logging.getLogger("menubar.app")
APP_PATH = ROOT / "dist" / "Telugu Voice Prompt.app"
LOGIN_AGENT = Path.home() / "Library" / "LaunchAgents" / "local.telugu-voice-prompt.menubar.plist"
STATUS_EVERY_S = 10.0
ICONS = {"idle": "mic", "listening": "mic.fill", "finishing": "ellipsis.circle", "offline": "mic.slash"}
LANG_FALLBACK = [{"code": "te", "name": "Telugu"}]
SHOW_WINDOW = "local.telugu-voice-prompt.show-window"   # sent by the app wrapper when the app is opened again
AT_LOGIN = "TVP_AT_LOGIN"            # set by the login item: start quietly, no window


def _later(seconds: float, fn) -> None:
    AppHelper.callLater(seconds, fn)


def _item(title: str, action: str | None = None, target=None, enabled: bool = True) -> NSMenuItem:
    item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
    if target is not None:
        item.setTarget_(target)
    item.setEnabled_(enabled)
    return item


class AppDelegate(NSObject):
    def applicationDidFinishLaunching_(self, _note) -> None:
        NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        self.settings = settings_store.load()
        self.logic = HotkeyLogic()
        self.engine_status: dict | None = None
        self.hud = HUD()
        self.engine = EngineClient(on_event=lambda m: AppHelper.callAfter(self.controller.on_event, m))
        self.controller = Controller(self.engine, Mic, self.hud, make_paster(_later),
                                     dispatch=AppHelper.callAfter, later=_later, settings=self.settings)
        self.controller.on_change = self.refreshIcon

        self.window = AppWindow.alloc().initWithSettings_(self.settings)
        self.window.on_settings = self.saveSettings
        self.window.on_login = self.setLogin
        self.item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
        self.buildMenu()
        self.refreshIcon()

        self._monitors = []
        self.installKeyMonitors()
        self.trusted = can_type(ask=True)
        log.info("started (key: %s, typing allowed: %s)", self.settings["key"], self.trusted)
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            STATUS_EVERY_S, self, "pollStatus:", None, True)
        threading.Thread(target=self.bootEngine, daemon=True).start()
        NSDistributedNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self, "showWindowNotification:", SHOW_WINDOW, None)
        if not os.environ.get(AT_LOGIN):
            self.window.show()                    # opened by hand: show the switch; at login stay in the menu bar

    @objc.python_method
    def installKeyMonitors(self) -> None:
        """(Re)install the key listeners. macOS only delivers keys to them once Accessibility is allowed."""
        for monitor in self._monitors:
            NSEvent.removeMonitor_(monitor)
        mask = NSEventMaskFlagsChanged | NSEventMaskKeyDown
        self._monitors = [
            NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(mask, self.onKeyEvent),
            NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, self.onLocalKeyEvent),
        ]

    # ---------- engine ----------
    @objc.python_method
    def bootEngine(self) -> None:
        ok = self.engine.ensure_running() and self.engine.connect()
        AppHelper.callAfter(self.updateStatus, self.engine.status() if ok else None)

    def pollStatus_(self, _timer) -> None:
        if not self.trusted and can_type():           # permission just granted: listen again, update the menu
            self.trusted = True
            log.info("Accessibility granted: key listener reinstalled")
            self.installKeyMonitors()
            self.buildMenu()
        threading.Thread(target=lambda: AppHelper.callAfter(self.updateStatus, self.engine.status()),
                         daemon=True).start()

    @objc.python_method
    def updateStatus(self, status: dict | None) -> None:
        first = self.engine_status is None and status is not None
        self.engine_status = status
        if first:
            self.buildMenu()                      # languages come from the engine
        self.statusLine.setTitle_(self.describe(status))
        self.syncWindow()
        self.refreshIcon()

    @staticmethod
    @objc.python_method
    def describe(status: dict | None) -> str:
        if status is None:
            return "Engine: not running"
        names = {"ready": "ready", "asleep": "asleep (wakes when you speak)", "loading": "loading…",
                 "starting": "loading…"}
        speech, llm = status.get("speech", "?"), status.get("llm", "?")
        if speech == llm:
            return f"Models: {names.get(speech, speech)}"
        return f"Speech: {names.get(speech, speech)} · English: {names.get(llm, llm)}"

    # ---------- keys ----------
    @objc.python_method
    def onLocalKeyEvent(self, event):
        self.onKeyEvent(event)
        return event

    @objc.python_method
    def onKeyEvent(self, event) -> None:
        key = KEYS[self.settings["key"]]
        now = time.monotonic()
        if event.type() == NSEventTypeFlagsChanged:
            if event.keyCode() != key.code:
                return
            is_down = bool(event.modifierFlags() & key.device_mask)
            actions = self.logic.down(now) if is_down else self.logic.up(now)
        else:
            actions = self.logic.escape(now) if event.keyCode() == ESCAPE else self.logic.other_key(now)
        for action in actions:
            self.controller.handle(action)

    # ---------- menu ----------
    @objc.python_method
    def refreshIcon(self) -> None:
        state = self.controller.state if self.engine_status is not None else "offline"
        if self.controller.state != "idle":
            state = self.controller.state
        image = NSImage.imageWithSystemSymbolName_accessibilityDescription_(ICONS[state], "Telugu Voice Prompt")
        image.setTemplate_(True)
        button = self.item.button()
        button.setImage_(image)
        button.setContentTintColor_(NSColor.systemRedColor() if state == "listening" else None)

    @objc.python_method
    def buildMenu(self) -> None:
        key = KEYS[self.settings["key"]].label
        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        self.headline = _item(self.headlineText(), enabled=False)
        menu.addItem_(self.headline)
        switch_item = NSMenuItem.alloc().init()
        self.menuSwitchView = switch_menu_view(self.settings["output"], self, "outputSwitched:")
        switch_item.setView_(self.menuSwitchView)
        menu.addItem_(switch_item)
        menu.addItem_(_item("Open Telugu Voice Prompt…", "openWindow:", self))
        menu.addItem_(NSMenuItem.separatorItem())
        self.statusLine = _item(self.describe(self.engine_status), enabled=False)
        menu.addItem_(self.statusLine)
        menu.addItem_(_item("Copy the last result", "copyLast:", self))
        menu.addItem_(NSMenuItem.separatorItem())

        languages = (self.engine_status or {}).get("languages") or LANG_FALLBACK
        lang_menu = NSMenu.alloc().init()
        for lang in languages:
            entry = _item(lang["name"], "pickLanguage:", self)
            entry.setRepresentedObject_(lang["code"])
            entry.setState_(1 if lang["code"] == self.settings["lang"] else 0)
            lang_menu.addItem_(entry)
        lang_item = _item("I speak")
        lang_item.setSubmenu_(lang_menu)
        menu.addItem_(lang_item)

        key_menu = NSMenu.alloc().init()
        for name, k in KEYS.items():
            entry = _item(k.label, "pickKey:", self)
            entry.setRepresentedObject_(name)
            entry.setState_(1 if name == self.settings["key"] else 0)
            key_menu.addItem_(entry)
        key_item = _item("Shortcut key")
        key_item.setSubmenu_(key_menu)
        menu.addItem_(key_item)

        login = _item("Start at login", "toggleLogin:", self)
        login.setState_(1 if LOGIN_AGENT.exists() else 0)
        menu.addItem_(login)
        menu.addItem_(NSMenuItem.separatorItem())
        menu.addItem_(_item("Free memory now (models sleep)", "freeMemory:", self))
        menu.addItem_(_item("Start the engine", "startEngine:", self))
        menu.addItem_(_item("Open the web page", "openWeb:", self))
        if not can_type():
            menu.addItem_(_item("Allow typing (Accessibility)…", "askAccessibility:", self))
        menu.addItem_(NSMenuItem.separatorItem())
        menu.addItem_(_item("Quit", "quit:", self))
        menu.addItem_(_item("Quit and stop the engine", "quitAll:", self))
        menu.addItem_(NSMenuItem.separatorItem())
        menu.addItem_(_item("Made by PS", enabled=False))
        self.item.setMenu_(menu)
        self.syncWindow()

    @objc.python_method
    def headlineText(self) -> str:
        key = KEYS[self.settings["key"]].label
        return f"Hold {key}, speak, let go → {settings_store.OUTPUTS[self.settings['output']]}"

    @objc.python_method
    def syncWindow(self) -> None:
        languages = (self.engine_status or {}).get("languages") or LANG_FALLBACK
        self.window.sync(self.settings, languages, LOGIN_AGENT.exists(), self.describe(self.engine_status))

    @objc.IBAction
    def copyLast_(self, _sender) -> None:
        from AppKit import NSPasteboard, NSPasteboardTypeString
        if self.controller.last_result:
            pb = NSPasteboard.generalPasteboard()
            pb.clearContents()
            pb.setString_forType_(self.controller.last_result, NSPasteboardTypeString)

    @objc.IBAction
    def pickLanguage_(self, sender) -> None:
        self.saveSettings({**self.settings, "lang": sender.representedObject()})

    @objc.IBAction
    def pickKey_(self, sender) -> None:
        self.saveSettings({**self.settings, "key": sender.representedObject()})

    @objc.IBAction
    def outputSwitched_(self, sender) -> None:
        self.saveSettings({**self.settings, "output": ORDER[sender.selectedSegment()]})

    @objc.IBAction
    def openWindow_(self, _sender) -> None:
        self.window.show()

    def showWindowNotification_(self, _note) -> None:
        self.window.show()                        # the app was opened again from Finder, the Dock or Launchpad

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _app, _visible) -> bool:
        self.window.show()                        # opening the app again (Finder, Launchpad) shows the window
        return True

    @objc.python_method
    def saveSettings(self, new: dict) -> None:
        old, self.settings = self.settings, settings_store.save(new)
        self.controller.settings = self.settings
        if self.settings["key"] != old["key"]:
            self.logic.reset()
        if {**old, "output": None} == {**self.settings, "output": None}:
            # only the output changed: update in place (the menu may be open with its switch in use)
            self.headline.setTitle_(self.headlineText())
            self.menuSwitchView.subviews()[0].setSelectedSegment_(ORDER.index(self.settings["output"]))
            self.syncWindow()
        else:
            self.buildMenu()
        log.info("settings: %s", self.settings)

    @objc.IBAction
    def toggleLogin_(self, _sender) -> None:
        self.setLogin(not LOGIN_AGENT.exists())

    @objc.python_method
    def setLogin(self, on: bool) -> None:
        if not on:
            LOGIN_AGENT.unlink(missing_ok=True)
        elif not LOGIN_AGENT.exists():
            LOGIN_AGENT.parent.mkdir(parents=True, exist_ok=True)
            LOGIN_AGENT.write_bytes(plistlib.dumps({
                "Label": "local.telugu-voice-prompt.menubar",
                "ProgramArguments": ["/usr/bin/open", "--env", f"{AT_LOGIN}=1", "-a", str(APP_PATH)],
                "RunAtLoad": True,
            }))
        self.buildMenu()

    @objc.IBAction
    def freeMemory_(self, _sender) -> None:
        threading.Thread(target=lambda: AppHelper.callAfter(self.updateStatus, self.engine.sleep_models()),
                         daemon=True).start()

    @objc.IBAction
    def startEngine_(self, _sender) -> None:
        threading.Thread(target=self.bootEngine, daemon=True).start()

    @objc.IBAction
    def openWeb_(self, _sender) -> None:
        webbrowser.open("http://127.0.0.1:8020")

    @objc.IBAction
    def askAccessibility_(self, _sender) -> None:
        can_type(ask=True)
        webbrowser.open("x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")

    @objc.IBAction
    def quit_(self, _sender) -> None:
        self.engine.close()
        NSApplication.sharedApplication().terminate_(None)

    @objc.IBAction
    def quitAll_(self, _sender) -> None:
        self.engine.close()
        self.engine.stop_engine()
        NSApplication.sharedApplication().terminate_(None)


def main() -> None:
    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(filename=ROOT / "logs" / "menubar.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = NSApplication.sharedApplication()
    delegate = AppDelegate.alloc().init()
    app.setDelegate_(delegate)
    AppHelper.runEventLoop()
