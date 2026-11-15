"""The menu-bar app's own settings, kept in ~/Library/Application Support/Telugu Voice Prompt/settings.json."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from .hotkey import KEYS

log = logging.getLogger("menubar.settings")
FOLDER = Path.home() / "Library" / "Application Support" / "Telugu Voice Prompt"
PATH = FOLDER / "settings.json"
OUTPUTS = {"telugu": "Telugu (as I said it)", "english": "English translation", "prompt": "English prompt"}
DEFAULTS = {"key": "right_option", "lang": "te", "output": "english"}


def _valid(settings: dict) -> dict:
    clean = dict(DEFAULTS)
    if settings.get("key") in KEYS:
        clean["key"] = settings["key"]
    if isinstance(settings.get("lang"), str) and 1 < len(settings["lang"]) < 8:
        clean["lang"] = settings["lang"]
    if settings.get("output") in OUTPUTS:
        clean["output"] = settings["output"]
    return clean


def load(path: Path = PATH) -> dict:
    try:
        return _valid(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return dict(DEFAULTS)
    except (OSError, ValueError) as e:
        log.warning("settings unreadable, using defaults: %s", e)
        return dict(DEFAULTS)


def save(settings: dict, path: Path = PATH) -> dict:
    """Validates, writes and returns the settings actually saved."""
    clean = _valid(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(clean, indent=2), encoding="utf-8")
    tmp.replace(path)
    return clean
