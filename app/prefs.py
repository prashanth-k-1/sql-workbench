"""Small saved settings for SQL Practice (theme, panels, last session, practice progress…).

Stored in ~/.config/sql-practice/prefs.json. Every read falls back to a default, so a missing or broken
file never stops the app."""

from __future__ import annotations

import json
import os
from pathlib import Path

from paths import DATA as HOME
FILE = HOME / "prefs.json"

DEFAULTS = {
    "theme": "charcoal",
    "help_panel": False,        # context help panel next to the editor (F1)
    "soft_wrap": False,
    "stop_on_error": False,
    "coach": True,              # plain-English explanation under each error
    "safety": True,             # ask before DELETE/UPDATE without WHERE, DROP, TRUNCATE
    "restore_session": True,
    "session": {},
    "practice": {},             # exercise id -> {"done": bool, "tries": int}
    "ran_ok": {},               # file path -> list of statement fingerprints that already succeeded
}

_cache: dict | None = None


def load() -> dict:
    global _cache
    if _cache is None:
        data = {}
        try:
            data = json.loads(FILE.read_text())
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        _cache = {**DEFAULTS, **data}
    return _cache


def get(key: str, default=None):
    v = load().get(key)
    return default if v is None and default is not None else v


def set(key: str, value) -> None:  # noqa: A001 (module-level setter, like prefs.set)
    load()[key] = value
    save()


def save() -> None:
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(load(), indent=1))
        tmp.replace(FILE)
    except Exception:
        pass
