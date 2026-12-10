"""Search database objects (Workbench's sidebar search box): type part of a name and find tables,
views, columns, routines, triggers and events in every database you can see."""

from __future__ import annotations

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label, OptionList, Static
from textual.widgets.option_list import Option

import db
import design

SYSTEM = "('information_schema','performance_schema','mysql','sys')"
ICON = {"table": ("▦", design.BLUE), "view": ("◫", design.LAVENDER), "column": ("·", design.MUTED),
        "PROCEDURE": ("ƒ", design.PINK), "FUNCTION": ("ƒ", design.PINK), "TRIGGER": ("⚡", design.YELLOW),
        "EVENT": ("⏰", design.YELLOW)}


def search(text: str, limit: int = 200) -> list[tuple]:
    """Return (kind, database, name, extra) rows whose name contains text (case-insensitive)."""
    like = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    out: list[tuple] = []
    _, rows = db.query(
        f"SELECT IF(TABLE_TYPE='VIEW','view','table'), TABLE_SCHEMA, TABLE_NAME, COALESCE(TABLE_ROWS,0) "
        f"FROM information_schema.TABLES WHERE TABLE_SCHEMA NOT IN {SYSTEM} AND TABLE_NAME LIKE %s "
        f"ORDER BY TABLE_NAME = %s DESC, TABLE_NAME LIMIT {limit}", (like, text))
    out += [(k, d, n, f"~{r} rows" if k == "table" else "view") for k, d, n, r in rows]
    _, rows = db.query(
        f"SELECT ROUTINE_TYPE, ROUTINE_SCHEMA, ROUTINE_NAME, '' FROM information_schema.ROUTINES "
        f"WHERE ROUTINE_SCHEMA NOT IN {SYSTEM} AND ROUTINE_NAME LIKE %s LIMIT {limit}", (like,))
    out += [(k, d, n, k.lower()) for k, d, n, _ in rows]
    _, rows = db.query(
        f"SELECT 'TRIGGER', TRIGGER_SCHEMA, TRIGGER_NAME, CONCAT(ACTION_TIMING,' ',EVENT_MANIPULATION,' on ',"
        f"EVENT_OBJECT_TABLE) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA NOT IN {SYSTEM} "
        f"AND TRIGGER_NAME LIKE %s LIMIT {limit}", (like,))
    out += list(rows)
    _, rows = db.query(
        f"SELECT 'EVENT', EVENT_SCHEMA, EVENT_NAME, 'event' FROM information_schema.EVENTS "
        f"WHERE EVENT_SCHEMA NOT IN {SYSTEM} AND EVENT_NAME LIKE %s LIMIT {limit}", (like,))
    out += list(rows)
    _, rows = db.query(
        f"SELECT 'column', TABLE_SCHEMA, CONCAT(TABLE_NAME,'.',COLUMN_NAME), COLUMN_TYPE "
        f"FROM information_schema.COLUMNS WHERE TABLE_SCHEMA NOT IN {SYSTEM} AND COLUMN_NAME LIKE %s "
        f"ORDER BY COLUMN_NAME = %s DESC, TABLE_NAME LIMIT {limit}", (like, text))
    out += list(rows)
    return out[:limit]


class SearchScreen(ModalScreen[tuple | None]):
    """Returns (kind, database, name) of the picked object, or None."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Close"),
                Binding("down", "into_list", show=False)]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog", id="search-box"):
            yield Label("[b]🔍 Search database objects[/b]")
            yield Input(placeholder="part of a table, view, column, procedure or trigger name…", id="s-text")
            yield Static("", id="s-count", classes="msg")
            yield OptionList(id="s-list")
            yield Static(Text("Enter opens it · ↓ moves into the list · Esc closes", style=design.MUTED))

    def on_mount(self) -> None:
        self.query_one("#s-text", Input).focus()

    def action_into_list(self) -> None:
        ol = self.query_one("#s-list", OptionList)
        if ol.option_count:
            ol.focus()
            ol.highlighted = 0

    @on(Input.Changed, "#s-text")
    def changed(self, event: Input.Changed) -> None:
        self.find(event.value.strip())

    @on(Input.Submitted, "#s-text")
    def submitted(self) -> None:
        ol = self.query_one("#s-list", OptionList)
        if ol.option_count:
            self.pick(ol.get_option_at_index(0).id)

    @work(thread=True, exclusive=True, group="search")
    def find(self, text: str) -> None:
        if not text:
            self.app.call_from_thread(self.show, text, [])
            return
        try:
            rows = search(text)
        except Exception as e:
            self.app.call_from_thread(self.query_one("#s-count", Static).update, Text(str(e), style="red"))
            return
        self.app.call_from_thread(self.show, text, rows)

    def show(self, text: str, rows: list[tuple]) -> None:
        if text != self.query_one("#s-text", Input).value.strip():
            return   # an older search finishing late
        ol = self.query_one("#s-list", OptionList)
        ol.clear_options()
        self.rows = {}
        for i, (kind, d, name, extra) in enumerate(rows):
            icon, colour = ICON.get(kind, ("•", design.TEXT))
            label = Text.assemble((f"{icon} ", colour), (name, "bold"), (f"  {d}", design.BLUE),
                                  (f"   {extra}", design.MUTED))
            ol.add_option(Option(label, id=str(i)))
            self.rows[str(i)] = (kind, d, name)
        self.query_one("#s-count", Static).update(
            "" if not text else Text(f"{len(rows)} match(es) for “{text}”" if rows else f"Nothing called “{text}”",
                                     style=design.MUTED))

    @on(OptionList.OptionSelected, "#s-list")
    def selected(self, event: OptionList.OptionSelected) -> None:
        self.pick(event.option.id)

    def pick(self, oid: str | None) -> None:
        if oid in getattr(self, "rows", {}):
            self.dismiss(self.rows[oid])
