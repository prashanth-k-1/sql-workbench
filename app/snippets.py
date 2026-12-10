"""Snippets: type a short name, press Tab, get the template. ($| marks where the cursor lands.)

Your own snippets live in ~/.config/sql-practice/snippets.json — add one by selecting text in the editor and
choosing ☰ More ▸ ✂ Snippets ▸ Save selection as a snippet."""

from __future__ import annotations

import json
import os
from pathlib import Path

from paths import DATA
FILE = DATA / "snippets.json"

DEFAULTS = {
    "sel": "SELECT $| FROM table_name;",
    "selw": "SELECT *\nFROM table_name\nWHERE $|;",
    "ins": "INSERT INTO table_name (column1, column2)\nVALUES ($|);",
    "upd": "UPDATE table_name\nSET column1 = $|\nWHERE id = ;",
    "del": "DELETE FROM table_name\nWHERE $|;",
    "ct": "CREATE TABLE $| (\n  id INT AUTO_INCREMENT PRIMARY KEY,\n  name VARCHAR(50) NOT NULL\n);",
    "cdb": "CREATE DATABASE $|;",
    "join": "SELECT *\nFROM table_a a\nJOIN table_b b ON b.a_id = a.id\nWHERE $|;",
    "grp": "SELECT column1, COUNT(*)\nFROM table_name\nGROUP BY column1$|;",
    "idx": "CREATE INDEX idx_$| ON table_name (column1);",
    "tx": "START TRANSACTION;\n$|\nCOMMIT;",
    "desc": "DESCRIBE $|;",
}


def load() -> dict[str, str]:
    mine = {}
    try:
        mine = json.loads(FILE.read_text())
        if not isinstance(mine, dict):
            mine = {}
    except Exception:
        mine = {}
    removed = set(mine.pop("_removed", []) or [])
    out = {k: v for k, v in DEFAULTS.items() if k not in removed}
    out.update({k: v for k, v in mine.items() if isinstance(v, str)})
    return out


def _mine() -> dict:
    try:
        d = json.loads(FILE.read_text())
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write(d: dict) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(d, indent=1))


def add(name: str, body: str) -> None:
    d = _mine()
    d[name] = body
    if name in d.get("_removed", []):
        d["_removed"].remove(name)
    _write(d)


def remove(name: str) -> None:
    d = _mine()
    d.pop(name, None)
    if name in DEFAULTS:
        d.setdefault("_removed", []).append(name)
    _write(d)


def expand(body: str, indent: str) -> tuple[str, int]:
    """(text to insert, cursor offset inside it). Lines after the first keep the current indent."""
    text = body.replace("\n", "\n" + indent)
    at = text.find("$|")
    if at < 0:
        return text, len(text)
    return text.replace("$|", "", 1), at


def menu(app) -> None:
    from editor_tools import PickScreen
    from workbench import ConfirmScreen, FormScreen
    snips = load()
    items = [("save", "＋ Save the selected text as a snippet…")]
    for k, v in sorted(snips.items()):
        items.append((f"s:{k}", f"{k:<8} {' '.join(v.replace('$|', '…').split())[:70]}"))

    def picked(key) -> None:
        if not key:
            return
        if key == "save":
            sel = app.editor.selected_text if app.current else ""
            if not sel.strip():
                app.notify("Select some SQL in the editor first, then save it as a snippet", severity="warning")
                return

            def named(vals) -> None:
                name = (vals or {}).get("name", "").strip()
                if name:
                    add(name, sel)
                    app.notify(f"Saved snippet “{name}” — type {name} then Tab")
            app.push_screen(FormScreen("Save as a snippet", [("name", "Short name (what you type before Tab)",
                                                              "e.g. top10", "")],
                                       "Tip: put $| in the text where the cursor should land.", "Save"), named)
            return
        name = key[2:]

        def action(k) -> None:
            if k == "insert":
                if not app.current:
                    app.notify("Open a file first (⌥N)", severity="warning")
                    return
                ed = app.editor
                row, col = ed.cursor_location
                indent = ed.document.get_line(row)[:len(ed.document.get_line(row)) -
                                                    len(ed.document.get_line(row).lstrip())]
                text, at = expand(snips[name], indent)
                ed.insert(text)
                ed.move_cursor(ed.document.get_location_from_index(
                    ed.document.get_index_from_location((row, col)) + at))
                app.query_one("#work").active = "editor-tab"
                ed.focus()
            elif k == "delete":
                def sure(ok) -> None:
                    if ok:
                        remove(name)
                        app.notify(f"Deleted snippet {name}")
                app.push_screen(ConfirmScreen("Delete snippet?", f"Remove the snippet “{name}”?", "Delete",
                                              danger=True), sure)
        app.push_screen(PickScreen(f"Snippet {name}", [("insert", "✎ Insert into the editor"),
                                                        ("delete", "🗑 Delete this snippet")]), action)
    app.push_screen(PickScreen("Snippets — or type the name in the editor and press Tab", items), picked)
