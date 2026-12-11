"""⌨ Every keyboard shortcut on one screen."""

from __future__ import annotations

from rich.table import Table
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

import design
from paths import IN_SQL_APP, keys

GROUPS = [
    ("Run", [("⌥R  /  F5", "Run the whole file (or the selection)"),
             ("⌥↵", "Run only the statement at the cursor"),
             ("⇧⌥R", "Run new — skip statements that already ran OK"),
             ("⌥E", "Visual Explain, with a verdict"),
             ("⌥F", "Format the SQL"),
             ("⌥H", "Query history"),
             ("⌥↑  ⌥↓", "Previous / next command from history")]),
    ("Files & tabs", [("⌥N", "New file or folder"), ("⌥O", "Open a file from Finder"), ("⌥S", "Save"),
                      ("⌥W", "Close tab"), ("⌥]  ⌥[", "Next / previous file tab")]),
    ("Find & edit", [("Ctrl+A", "Select everything in the file"),
                     ("Ctrl+X", "Cut the selection — or the whole line if nothing is selected"),
                     ("Ctrl+C  Ctrl+V", "Copy / paste"), ("Ctrl+Z  Ctrl+Y", "Undo / redo"),
                     ("Ctrl+U", "Delete from the cursor to the line start"),
                     ("⌥⌫", "Delete the word before the cursor"),
                     ("Shift+arrows", "Select text (double-click: a word)"),
                     ("Ctrl+F", "Find & replace"), ("Ctrl+G  /  F3", "Find next"),
                     ("Ctrl+Space", "Autocomplete (Tab/Enter accepts, Esc closes)"),
                     ("name + Tab", "Insert a snippet (sel, ins, upd, del, ct, join, grp…)"),
                     ("F1", "Context help for the word under the cursor")]),
    ("Database", [("⌥D", "Choose a database"), ("⌥K", "Connections"), ("⌥G", "Home (connection tiles)"),
                  ("F6", "Search all objects"), ("⌥T", "Sidebar: Files ⇄ Database"),
                  ("⌥L", "Move between sidebar and editor"),
                  ("M  /  right-click", "Menu for the database, table or cell")]),
    ("Learn", [("⌥P", "Practice exercises"), ("F2", "Check my practice answer")]),
    ("Result grid", [("double-click", "Edit a cell, then ✓ Apply"), ("M", "Cell menu"), ("V", "Open the full value"),
                     ("A  /  Del", "Add / delete a row (table data view)")]),
    ("App", [("Ctrl+P", "Command palette — search every command"), ("⌥Q", "Quit")]),
]


def render() -> Table:
    grid = Table.grid(padding=(0, 3))
    grid.add_column()
    grid.add_column()
    cols = [Table.grid(padding=(0, 2)), Table.grid(padding=(0, 2))]
    for c in cols:
        c.add_column(style=f"bold {design.ORANGE}", no_wrap=True, width=13)
        c.add_column(style=design.TEXT, width=50)
    half = (len(GROUPS) + 1) // 2
    for i, (title, keys_) in enumerate(GROUPS):
        c = cols[0 if i < half else 1]
        c.add_row(Text(title, style=f"bold {design.BLUE}"), "")
        for k, what in keys_:
            c.add_row(keys(k), keys(what))
        c.add_row("", "")
    grid.add_row(*cols)
    return grid


class KeysScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]
    DEFAULT_CSS = """
    KeysScreen { align: center middle; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide", id="keys-dialog"):
            yield Static(Text("⌨ Keyboard shortcuts", style="bold"))
            yield Static(Text("⌘ is the Command key. The ⌥ (Option) and Ctrl versions work too." if IN_SQL_APP else
                              "⌥ is the Option key. Each ⌥ shortcut also works with Ctrl (Ctrl+R, Ctrl+S…).",
                              style=design.MUTED))
            with VerticalScroll(id="keys-scroll"):
                yield Static(render())
            with Horizontal(classes="buttons"):
                yield Button("Close", id="keys-close")

    @on(Button.Pressed, "#keys-close")
    def close(self) -> None:
        self.dismiss(None)
