"""Finished prompts, kept in a local file (history.jsonl) so nothing you dictated is lost. Never leaves the Mac."""
from __future__ import annotations

import json
import logging
from datetime import datetime

from . import config

log = logging.getLogger("tvp.history")


def append(record: dict) -> None:
    entry = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), **record}
    try:
        with config.HISTORY.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        log.exception("could not save history")


def recent(limit: int = 30) -> list[dict]:
    """Newest first."""
    if not config.HISTORY.exists():
        return []
    entries = []
    for line in config.HISTORY.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries[::-1]
