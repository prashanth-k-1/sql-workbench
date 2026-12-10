"""Several connections at once: open another SQL Practice window on a chosen connection.

Workbench keeps one tab per open connection; a terminal app does the same with one window per connection.
The new window runs its own `sql` (own connection, own transaction) and starts on Home, connecting to
the chosen tile at once — so a password prompt still works there."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent / "sql_app.py"


def command(profile_id: str, root: str | Path) -> list[str]:
    return [sys.executable, str(APP), "--connect", profile_id, str(root)]


def terminal() -> str:
    t = os.environ.get("TERM_PROGRAM", "")
    if t == "SQLApp" and os.environ.get("SQL_APP_BUNDLE"):
        return "sqlapp"
    if t == "iTerm.app":
        return "iterm"
    if t.lower() == "ghostty" or os.environ.get("GHOSTTY_RESOURCES_DIR"):
        return "ghostty"
    if t == "WezTerm" and shutil.which("wezterm"):
        return "wezterm"
    if os.environ.get("KITTY_WINDOW_ID") and shutil.which("kitty"):
        return "kitty"
    return "terminal"


def _osa(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def launch_args(profile_id: str, root: str | Path, kind: str | None = None) -> list[str]:
    cmd = command(profile_id, root)
    line = " ".join(shlex.quote(c) for c in cmd)
    kind = kind or terminal()
    if kind == "iterm":
        return ["osascript", "-e", f'tell application "iTerm" to create window with default profile command {_osa(line)}',
                "-e", 'tell application "iTerm" to activate']
    if kind == "sqlapp":
        return ["open", "-n", os.environ["SQL_APP_BUNDLE"], "--args", "--run"] + cmd
    if kind == "ghostty":
        return ["open", "-na", "Ghostty", "--args", "-e"] + cmd
    if kind == "wezterm":
        return ["wezterm", "start", "--"] + cmd
    if kind == "kitty":
        return ["kitty", "--detach"] + cmd
    return ["osascript", "-e", f'tell application "Terminal" to do script {_osa(line)}',
            "-e", 'tell application "Terminal" to activate']


def open_window(profile_id: str, root: str | Path) -> tuple[bool, str]:
    args = launch_args(profile_id, root)
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=20)
    except Exception as e:
        return False, str(e)
    if r.returncode:
        err = (r.stderr or r.stdout).strip()
        if "-1743" in err or "not allowed" in err.lower():
            err = ("macOS blocked it: allow your terminal under System Settings ▸ Privacy & Security ▸ "
                   "Automation, then try again.")
        return False, err or "the terminal refused to open a window"
    return True, ""


def open_for(app, profile: dict) -> None:
    ok, msg = open_window(profile["id"], app.root)
    if ok:
        app.notify(f"Opened a new window on {profile['name']} — each window keeps its own connection")
    else:
        app.notify(f"Couldn't open a new window: {msg}", severity="error", timeout=12)


def pick_and_open(app) -> None:
    import connections as cx
    from editor_tools import PickScreen
    data = cx.load()
    items = [(p["id"], f"{p['name']}   {p.get('user', '')}@{p.get('host', '')}") for p in data["profiles"]]

    def picked(pid):
        p = cx.find(data, pid) if pid else None
        if p:
            open_for(app, p)
    app.push_screen(PickScreen("Open which connection in a new window?", items), picked)
