"""Workbench features for the SQL Practice app: database tree, table data grid,
structure editor, table designer, ER diagram, CSV import, server status."""

from __future__ import annotations

import hashlib
import time
import re
import os

import pymysql
from rich.text import Text
from textual import events, on, work
from textual.message import Message
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import ScrollableContainer, Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.suggester import SuggestFromList
from textual.widgets import (Button, Checkbox, DataTable, Input, Label, Select, Static,
                             TabbedContent, TabPane, TextArea, Tree)

import connections as cx
import db
from db import lit, q

TYPES = ["INT", "BIGINT", "TINYINT", "SMALLINT", "DECIMAL(10,2)", "FLOAT", "DOUBLE",
         "VARCHAR(50)", "VARCHAR(100)", "VARCHAR(255)", "CHAR(10)", "TEXT", "LONGTEXT",
         "DATE", "DATETIME", "TIMESTAMP", "TIME", "YEAR", "BOOLEAN", "JSON", "BLOB",
         "ENUM('a','b')"]
PAGE = 200


def pane_id(prefix: str, *parts: str) -> str:
    return prefix + "-" + hashlib.md5("\x00".join(parts).encode()).hexdigest()[:10]


def show(v) -> Text | str:
    if v is None:
        return Text("NULL", style="dim italic")
    if isinstance(v, (bytes, bytearray)):
        return Text(f"<{len(v)} bytes>", style="dim")
    s = str(v)
    return s if len(s) <= 60 else s[:57] + "…"


def err_text(e: Exception) -> str:
    if isinstance(e, pymysql.err.MySQLError) and len(e.args) >= 2:
        return f"ERROR {e.args[0]}: {e.args[1]}"
    return f"ERROR: {e}"


OBJECT_KINDS = {
    "VIEW": ("◫", "Views"),
    "PROCEDURE": ("ƒ", "Stored procedures"),
    "FUNCTION": ("ƒ", "Functions"),
    "TRIGGER": ("⚡", "Triggers"),
    "EVENT": ("⏰", "Events"),
}


# =====================================================================
#  Pop-up screens
# =====================================================================

class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [Binding("escape", "dismiss(False)", "Cancel")]

    def __init__(self, title: str, message: str, button: str = "Yes", danger: bool = False,
                 type_to_confirm: str | None = None) -> None:
        super().__init__()
        self.t, self.m, self.b, self.danger, self.need = title, message, button, danger, type_to_confirm

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(f"[b]{self.t}[/b]")
            yield Static(Text(self.m), classes="msg")
            if self.need:
                yield Input(placeholder=f"type {self.need} to confirm", id="confirm-text")
            with Horizontal(classes="buttons"):
                yield Button(self.b, variant="error" if self.danger else "primary", id="yes",
                             disabled=bool(self.need))
                yield Button("Cancel", id="no")

    @on(Input.Changed, "#confirm-text")
    def typed(self, e: Input.Changed) -> None:
        self.query_one("#yes", Button).disabled = e.value.strip() != self.need

    @on(Button.Pressed, "#yes")
    def yes(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#no")
    def no(self) -> None:
        self.dismiss(False)


class FormScreen(ModalScreen[dict | None]):
    """Generic form: fields = [(key, label, placeholder, value)]."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, title: str, fields: list[tuple[str, str, str, str]], note: str = "",
                 button: str = "Save", null_checkbox: bool = False) -> None:
        super().__init__()
        self.t, self.fields, self.note, self.b, self.null_cb = title, fields, note, button, null_checkbox

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]{self.t}[/b]")
            if self.note:
                yield Static(Text(self.note), classes="msg")
            with VerticalScroll(classes="form"):
                for key, label, ph, val in self.fields:
                    yield Label(label)
                    yield Input(value=val, placeholder=ph, id=f"f-{key}",
                                password=key in ("pw", "password"))
            if self.null_cb:
                yield Checkbox("Set to NULL (empty)", id="set-null")
            with Horizontal(classes="buttons"):
                yield Button(self.b, variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        inputs = self.query(Input)
        if inputs:
            inputs.first().focus()

    def collect(self) -> dict:
        out = {k: self.query_one(f"#f-{k}", Input).value for k, *_ in self.fields}
        if self.null_cb:
            out["__null__"] = self.query_one("#set-null", Checkbox).value
        return out

    @on(Input.Submitted)
    def submitted(self, e: Input.Submitted) -> None:
        ids = [f"f-{k}" for k, *_ in self.fields]
        i = ids.index(e.input.id) if e.input.id in ids else -1
        if 0 <= i < len(ids) - 1:
            self.query_one(f"#{ids[i + 1]}", Input).focus()
        else:
            self.dismiss(self.collect())

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        self.dismiss(self.collect())

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class ColumnScreen(ModalScreen[dict | None]):
    """Add or edit one column."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, col: dict | None, refs: list[str], editing: bool = False) -> None:
        super().__init__()
        self.col = col or dict(name="", type="VARCHAR(100)", nn=False, ai=False, unique=False,
                               pk=False, default="", ref="")
        self.refs, self.editing = refs, editing

    def compose(self) -> ComposeResult:
        c = self.col
        with Vertical(classes="dialog wide"):
            yield Static("[b]Edit column[/b]" if self.editing else "[b]Add column[/b]")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Name")
                    yield Input(c["name"], placeholder="e.g. email", id="c-name")
                with Vertical():
                    yield Label("Type  [dim](start typing for suggestions)[/dim]")
                    yield Input(c["type"], id="c-type", suggester=SuggestFromList(TYPES, case_sensitive=False))
            yield Label("Default value  [dim](optional, e.g. 0, 'none', CURRENT_TIMESTAMP)[/dim]")
            yield Input(c.get("default") or "", id="c-default")
            with Horizontal(classes="checks"):
                yield Checkbox("Primary key", c.get("pk", False), id="c-pk", disabled=self.editing)
                yield Checkbox("Not null", c.get("nn", False), id="c-nn")
                yield Checkbox("Auto increment", c.get("ai", False), id="c-ai")
                yield Checkbox("Unique", c.get("unique", False), id="c-unique")
            yield Label("Links to (foreign key)  [dim]optional[/dim]")
            yield Select([(r, r) for r in self.refs], prompt="— none —", id="c-ref",
                         value=c.get("ref") if c.get("ref") in self.refs else Select.NULL,
                         disabled=self.editing or not self.refs)
            with Horizontal(classes="buttons"):
                yield Button("Save column", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        name = self.query_one("#c-name", Input).value.strip()
        if not name:
            self.notify("Give the column a name", severity="warning")
            return
        ref = self.query_one("#c-ref", Select).value
        self.dismiss(dict(
            name=name,
            type=self.query_one("#c-type", Input).value.strip() or "VARCHAR(255)",
            default=self.query_one("#c-default", Input).value.strip(),
            pk=self.query_one("#c-pk", Checkbox).value,
            nn=self.query_one("#c-nn", Checkbox).value,
            ai=self.query_one("#c-ai", Checkbox).value,
            unique=self.query_one("#c-unique", Checkbox).value,
            ref="" if ref is Select.NULL else ref,
        ))

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class NewTableScreen(ModalScreen[tuple[str, str] | None]):
    """Table designer: build columns with a form, see the SQL it makes."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, database: str, refs: list[str]) -> None:
        super().__init__()
        self.database, self.refs = database, refs
        self.cols = [dict(name="id", type="INT", pk=True, ai=True, nn=True, unique=False, default="", ref="")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog designer"):
            yield Static(f"[b]New table[/b] in [green]{self.database}[/green]")
            yield Label("Table name")
            yield Input(placeholder="e.g. courses", id="t-name")
            yield Label("Columns  [dim](click a row, then Edit / Remove)[/dim]")
            yield DataTable(id="t-cols", cursor_type="row")
            with Horizontal(classes="buttons left"):
                yield Button("＋ Add column", id="add", compact=True)
                yield Button("✎ Edit", id="edit", compact=True)
                yield Button("✕ Remove", id="remove", compact=True)
                yield Button("↑", id="up", compact=True)
                yield Button("↓", id="down", compact=True)
            yield Label("SQL this will run")
            yield TextArea.code_editor("", language="sql", read_only=True, id="t-sql", theme="vscode_dark")
            with Horizontal(classes="buttons"):
                yield Button("Create table", variant="success", id="ok")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.refresh_cols()
        self.query_one("#t-name", Input).focus()

    def sql(self) -> str:
        name = self.query_one("#t-name", Input).value.strip() or "new_table"
        return db.create_table_sql(name, self.cols)

    def refresh_cols(self) -> None:
        t = self.query_one("#t-cols", DataTable)
        keep = t.cursor_row
        t.clear(columns=True)
        tick = lambda b: "✓" if b else ""
        rows = [(c["name"], c["type"], tick(c.get("pk")), tick(c.get("nn") or c.get("pk")),
                 tick(c.get("ai")), tick(c.get("unique")), c.get("default") or "", c.get("ref") or "")
                for c in self.cols]
        heads = ("Name", "Type", "PK", "Not null", "Auto inc", "Unique", "Default", "Links to")
        for i, h in enumerate(heads):
            t.add_column(h, width=max([len(h)] + [len(r[i]) for r in rows]))
        for r in rows:
            t.add_row(*r)
        if self.cols:
            t.move_cursor(row=min(keep, len(self.cols) - 1))
        self.query_one("#t-sql", TextArea).load_text(self.sql())

    @on(Input.Changed, "#t-name")
    def renamed(self) -> None:
        self.query_one("#t-sql", TextArea).load_text(self.sql())

    @on(Button.Pressed, "#add")
    def add(self) -> None:
        def done(c):
            if c:
                self.cols.append(c)
                self.refresh_cols()
        self.app.push_screen(ColumnScreen(None, self.refs), done)

    @on(Button.Pressed, "#edit")
    @on(DataTable.RowSelected, "#t-cols")
    def edit(self) -> None:
        i = self.query_one("#t-cols", DataTable).cursor_row
        if not (0 <= i < len(self.cols)):
            return

        def done(c):
            if c:
                self.cols[i] = c
                self.refresh_cols()
        self.app.push_screen(ColumnScreen(dict(self.cols[i]), self.refs), done)

    @on(Button.Pressed, "#remove")
    def remove_col(self) -> None:
        i = self.query_one("#t-cols", DataTable).cursor_row
        if 0 <= i < len(self.cols):
            self.cols.pop(i)
            self.refresh_cols()

    @on(Button.Pressed, "#up")
    def up(self) -> None:
        t = self.query_one("#t-cols", DataTable)
        i = t.cursor_row
        if i > 0:
            self.cols[i - 1], self.cols[i] = self.cols[i], self.cols[i - 1]
            self.refresh_cols()
            t.move_cursor(row=i - 1)

    @on(Button.Pressed, "#down")
    def down(self) -> None:
        t = self.query_one("#t-cols", DataTable)
        i = t.cursor_row
        if i < len(self.cols) - 1:
            self.cols[i + 1], self.cols[i] = self.cols[i], self.cols[i + 1]
            self.refresh_cols()
            t.move_cursor(row=i + 1)

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        name = self.query_one("#t-name", Input).value.strip()
        if not name:
            self.notify("Give the table a name", severity="warning")
            return
        if not self.cols:
            self.notify("Add at least one column", severity="warning")
            return
        self.dismiss((name, self.sql()))

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class ImportScreen(ModalScreen[dict | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, database: str, table_names: list[str], into: str | None = None) -> None:
        super().__init__()
        self.database, self.table_names, self.into = database, table_names, into

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]Import CSV[/b] into [green]{self.database}[/green]")
            yield Label("CSV file")
            with Horizontal(classes="row"):
                yield Input(placeholder="/path/to/file.csv", id="i-path")
                yield Button("Choose…", id="choose", compact=True)
            yield Static("", id="i-preview", classes="msg")
            yield Label("Put the rows into")
            opts = [("＋ a new table", "__new__")] + [(t, t) for t in self.table_names]
            yield Select(opts, allow_blank=False, value=self.into or "__new__", id="i-target")
            yield Label("New table name")
            yield Input(placeholder="taken from the file name", id="i-name")
            with Horizontal(classes="checks"):
                yield Checkbox("First row has column names", True, id="i-header")
                yield Checkbox("Add an id primary key (new table)", True, id="i-id")
            with Horizontal(classes="buttons"):
                yield Button("Import", variant="success", id="ok")
                yield Button("Cancel", id="cancel")

    def set_path(self, path: str) -> None:
        self.query_one("#i-path", Input).value = path

    @on(Button.Pressed, "#choose")
    def choose(self) -> None:
        self.app.finder("file", self.set_path, prompt="Choose a CSV file")

    @on(Input.Changed, "#i-path")
    def preview(self, e: Input.Changed) -> None:
        import os
        p = os.path.expanduser(e.value.strip())
        box = self.query_one("#i-preview", Static)
        if not os.path.isfile(p):
            box.update("[dim]Pick a .csv file to see a preview[/dim]")
            return
        try:
            with open(p, encoding="utf-8-sig", errors="replace") as f:
                lines = [next(f, "").rstrip("\n") for _ in range(4)]
        except OSError as ex:
            box.update(f"[red]{ex}[/red]")
            return
        box.update("[dim]" + "\n".join(l[:90] for l in lines if l) + "[/dim]")
        name = self.query_one("#i-name", Input)
        if not name.value:
            name.value = db.safe_name(os.path.splitext(os.path.basename(p))[0])

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        import os
        path = os.path.expanduser(self.query_one("#i-path", Input).value.strip())
        if not os.path.isfile(path):
            self.notify("Choose a CSV file first", severity="warning")
            return
        target = self.query_one("#i-target", Select).value
        name = self.query_one("#i-name", Input).value.strip()
        if target == "__new__" and not name:
            self.notify("Give the new table a name", severity="warning")
            return
        self.dismiss(dict(path=path, target=target, name=name,
                          header=self.query_one("#i-header", Checkbox).value,
                          add_id=self.query_one("#i-id", Checkbox).value))

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


# =====================================================================
#  Left sidebar: database tree
# =====================================================================

class DbTree(Tree):
    """Databases → tables → columns, plus action rows (new table, ER diagram, ...)."""

    BINDINGS = [Binding("m", "menu", "Menu", show=False)]

    class Menu(Message):
        def __init__(self, data: tuple) -> None:
            super().__init__()
            self.data = data

    MENU_KINDS = ("db", "table", "col", "object", "gtable")

    async def _on_click(self, event: events.Click) -> None:
        if event.button == 3:   # right-click: Workbench-style menu for that row
            meta = event.style.meta
            if "line" in meta:
                node = self.get_node_at_line(meta["line"])
                if node is not None:
                    self.cursor_line = meta["line"]
                    if node.data and node.data[0] in self.MENU_KINDS:
                        self.post_message(self.Menu(node.data))
            event.stop()
            return
        await super()._on_click(event)

    def action_menu(self) -> None:
        node = self.cursor_node
        if node is not None and node.data and node.data[0] in self.MENU_KINDS:
            self.post_message(self.Menu(node.data))

    def __init__(self, **kw) -> None:
        super().__init__("MySQL", **kw)
        self.show_root = False
        self.current_db = "practice"

    def rebuild_generic(self, current_db: str) -> None:
        """PostgreSQL / SQL Server / SQLite: databases → schemas → tables & views → columns."""
        import design
        import engines
        p = db.ACTIVE
        eng = engines.engine(p)
        expanded = {n.data[1:] for n in self._all_nodes() if n.is_expanded and n.data}
        self.clear()
        try:
            with engines.open_conn(p, db.password(), current_db or None) as c:
                dbs = engines.databases(c)
                cat = engines.catalog(c)
        except Exception as e:
            self.root.add_leaf(Text(f"⚠ Can't reach {p['name']}", style="red"))
            msg = engines.error_text(e)
            for i in range(0, min(len(msg), 180), 32):
                self.root.add_leaf(Text(msg[i:i + 32], style="dim"))
            self.root.add_leaf(Text("↻ Retry", style="bold"), data=("refresh",))
            self.root.add_leaf(Text("🔌 Connections… (⌥K)", style="blue"), data=("connections",))
            return
        self.root.add_leaf(Text(f"{engines.ICONS[eng]} {engines.label(p)} · {p['name']}", style="bold"))
        for d in dbs:
            here = d == current_db or len(dbs) == 1
            dn = self.root.add(Text(f"⛁ {d}", style=f"bold {design.ORANGE}" if here else ""), data=("db", d))
            if not here:
                continue
            for schema, tables in cat.items():
                sn = dn.add(Text(f"▤ {schema}", style=design.LAVENDER), data=("schema", d, schema))
                for t, info in tables.items():
                    icon = "👁" if info["kind"] == "view" else "▦"
                    tn = sn.add(Text.assemble(f"{icon} {t}", (f"  {len(info['columns'])} cols", "dim")),
                                data=("gtable", schema, t))
                    for col, ty, pk in info["columns"]:
                        tn.add_leaf(Text.assemble(("🔑 " if pk else "   "), col, (f"  {ty}", "dim")),
                                    data=("gcol", schema, t, col))
                    if ("gtable", schema, t)[1:] in expanded:
                        tn.expand()
                if (d, schema) in expanded or schema == engines.default_schema(eng) or len(cat) == 1:
                    sn.expand()
            dn.expand()
        self.root.add_leaf(Text("↻ Refresh", style="dim"), data=("refresh",))
        self.root.add_leaf(Text("🔌 Connections… (⌥K)", style="blue"), data=("connections",))
        self.root.add_leaf(Text("🪟 Open a connection in a new window…", style="blue"), data=("window",))
        self.root.add_leaf(Text("🐍 Scripting shell", style="blue"), data=("scripting",))
        self.root.add_leaf(Text("ⓘ Server pages, EXPLAIN and ER are MySQL tools", style="dim"))

    def rebuild(self, current_db: str) -> None:
        import engines
        if not engines.is_mysql(db.ACTIVE):
            self.current_db = current_db
            self.rebuild_generic(current_db)
            return
        self.current_db = current_db
        expanded = {n.data[1:] for n in self._all_nodes() if n.is_expanded and n.data}
        cursor_data = self.cursor_node.data if self.cursor_node else None
        self.clear()
        try:
            dbs = db.databases()
            _, colrows = db.query(
                "SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, COLUMN_KEY "
                "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA NOT IN "
                "('information_schema','performance_schema','mysql','sys') "
                "ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION")
            _, fkrows = db.query(
                "SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME "
                "FROM information_schema.KEY_COLUMN_USAGE WHERE REFERENCED_TABLE_NAME IS NOT NULL")
            _, tabrows = db.query(
                "SELECT TABLE_SCHEMA, TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA NOT IN ('information_schema','performance_schema','mysql','sys') "
                "ORDER BY TABLE_NAME")
            objects = db.schema_objects()
        except Exception as e:  # server down
            self.root.add_leaf(Text(f"⚠ Can't reach {db.ACTIVE['name']}", style="red"))
            for i in range(0, min(len(str(e)), 180), 32):
                self.root.add_leaf(Text(str(e)[i:i + 32], style="dim"))
            if cx.is_local(db.ACTIVE):
                self.root.add_leaf(Text("Server stopped? brew services start mysql", style="dim"))
            self.root.add_leaf(Text("↻ Retry", style="bold"), data=("refresh",))
            self.root.add_leaf(Text("🔌 Connections… (⌥K)", style="blue"), data=("connections",))
            self.root.add_leaf(Text("⚙ Server (start / stop)", style="blue"), data=("server",))
            return
        fk = {(r[0], r[1], r[2]): f"{r[3]}.{r[4]}" for r in fkrows}
        cols: dict[tuple[str, str], list] = {}
        for s, t, c, ty, key in colrows:
            cols.setdefault((s, t), []).append((c, ty, key))

        self.root.add_leaf(Text("🔍 Search objects…  F6", style="blue"), data=("search",))
        for d in dbs:
            mark = Text(" ● in use", style="green") if d == current_db else Text("")
            dn = self.root.add(Text.assemble(("🗄  ", ""), (d, "bold"), mark), data=("db", d))
            for s, t, ty in tabrows:
                if s != d or ty == "VIEW":
                    continue
                icon = "▦ "
                tn = dn.add(Text.assemble((icon, "cyan"), t), data=("table", d, t))
                for c, cty, key in cols.get((d, t), []):
                    ref = fk.get((d, t, c))
                    tag = ("PK ", "yellow") if key == "PRI" else (("FK ", "magenta") if ref else ("   ", ""))
                    tn.add_leaf(Text.assemble(tag, c, (f" {cty}", "dim"),
                                              (f" → {ref}", "magenta") if ref else ""),
                                data=("col", d, t, c))
                if ("table", d, t)[1:] in expanded:
                    tn.expand()
            dn.add_leaf(Text("＋ New table…", style="green"), data=("new_table", d))
            for kind, (icon, label) in OBJECT_KINDS.items():
                names = objects.get((d, kind), [])
                fn = dn.add(Text.assemble((icon + " ", "cyan"), label, (f" ({len(names)})", "dim")),
                            data=("folder", d, kind))
                for name, info in names:
                    fn.add_leaf(Text.assemble(name, (f"  {info}" if info else "", "dim")),
                                data=("object", d, kind, name))
                fn.add_leaf(Text(f"＋ New {kind.lower()}…", style="green"), data=("new_object", d, kind))
                if (d, kind) in expanded:
                    fn.expand()
            dn.add_leaf(Text("◇ ER diagram", style="blue"), data=("er", d))
            dn.add_leaf(Text("⟲ Reverse engineer to model", style="blue"), data=("reverse", d))
            dn.add_leaf(Text("⇪ Import CSV…", style="blue"), data=("import", d))
            dn.add_leaf(Text("⤓ Backup to .sql…", style="blue"), data=("backup", d))
            dn.add_leaf(Text("⤒ Restore from .sql…", style="blue"), data=("restore", d))
            dn.add_leaf(Text("🗑 Delete database…", style="red"), data=("drop_db", d))
            if (d,) in expanded or d == current_db:
                dn.expand()
        self.root.add_leaf(Text("＋ New database…", style="green"), data=("new_db",))
        self.root.add_leaf(Text("⚙ Server status & users", style="blue"), data=("server",))
        self.root.add_leaf(Text("📜 Server logs", style="blue"), data=("logs",))
        self.root.add_leaf(Text("📐 Models (design offline)…", style="blue"), data=("models",))
        self.root.add_leaf(Text("⇄ Compare databases", style="blue"), data=("compare",))
        self.root.add_leaf(Text("⇪ Migrate from SQLite, CSV, PostgreSQL, SQL Server…", style="blue"), data=("migrate",))
        self.root.add_leaf(Text("⤓ Backup & restore", style="blue"), data=("backups",))
        self.root.add_leaf(Text("📈 Performance dashboard", style="blue"), data=("dashboard",))
        self.root.add_leaf(Text("📊 Performance reports", style="blue"), data=("reports",))
        self.root.add_leaf(Text("🎛 Server variables", style="blue"), data=("variables",))
        self.root.add_leaf(Text("🔌 Connections… (⌥K)", style="blue"), data=("connections",))
        self.root.add_leaf(Text("🪟 Open a connection in a new window…", style="blue"), data=("window",))
        self.root.add_leaf(Text("🐍 Scripting shell", style="blue"), data=("scripting",))
        self.root.add_leaf(Text("🧩 Plugins…", style="blue"), data=("plugins",))
        self.root.add_leaf(Text("↻ Refresh", style="dim"), data=("refresh",))
        if cursor_data:
            for n in self._all_nodes():
                if n.data == cursor_data:
                    self.call_after_refresh(self.move_cursor, n)
                    break

    def _all_nodes(self):
        stack = list(self.root.children)
        while stack:
            n = stack.pop()
            yield n
            stack.extend(n.children)


# =====================================================================
#  Right side tabs
# =====================================================================

class TablePane(TabPane):
    """A table: Data grid (view/edit), Structure (columns), CREATE SQL."""
    BINDINGS = [
        Binding("a", "add_row", "Add row"),
        Binding("delete,backspace", "delete_row", "Delete row"),
        Binding("f5", "reload", "Refresh", show=False),
    ]

    def __init__(self, database: str, table: str) -> None:
        super().__init__(f"▦ {table}", id=pane_id("t", database, table))
        self.database, self.table = database, table
        self.page = 0
        self.total = 0
        self.cols: list[dict] = []
        self.pk: list[str] = []
        self.rows: list[tuple] = []
        self._hl = (None, 0.0)

    def compose(self) -> ComposeResult:
        with TabbedContent(classes="inner"):
            with TabPane("Data"):
                with Horizontal(classes="toolbar"):
                    yield Button("↻", id="reload", compact=True, tooltip="Refresh")
                    yield Button("＋ Add row", id="add", compact=True)
                    yield Button("✎ Edit cell", id="edit", compact=True)
                    yield Button("✕ Delete row", id="delete", compact=True)
                    yield Button("◀", id="prev", compact=True)
                    yield Static("", id="page", classes="pageinfo")
                    yield Button("▶", id="next", compact=True)
                    yield Button("⤓ Export CSV", id="export", compact=True)
                    yield Button("⇪ Import CSV", id="import", compact=True)
                yield DataTable(id="grid", cursor_type="cell", zebra_stripes=True)
            with TabPane("Structure"):
                with Horizontal(classes="toolbar"):
                    yield Button("＋ Add column", id="addcol", compact=True)
                    yield Button("✎ Edit column", id="editcol", compact=True)
                    yield Button("✕ Drop column", id="dropcol", compact=True)
                    yield Button("Rename table", id="rename", compact=True)
                    yield Button("Empty table", id="truncate", compact=True)
                    yield Button("Delete table", id="droptable", compact=True, variant="error")
                yield DataTable(id="colgrid", cursor_type="row", zebra_stripes=True)
                yield Static("", id="keys", classes="keys")
            with TabPane("Indexes & keys"):
                with Horizontal(classes="toolbar"):
                    yield Button("＋ Add index", id="ix-add", compact=True)
                    yield Button("✕ Drop index", id="ix-drop", compact=True)
                    yield Button("＋ Add foreign key", id="fk-add", compact=True)
                    yield Button("✕ Drop foreign key", id="fk-drop", compact=True)
                yield Static("[b]Indexes[/b]  [dim]click one, then Drop[/dim]", classes="sub")
                yield DataTable(id="ixgrid", cursor_type="row", zebra_stripes=True, classes="smallgrid")
                yield Static("[b]Foreign keys[/b]  [dim]columns in this table that point to another table[/dim]",
                             classes="sub")
                yield DataTable(id="fkgrid", cursor_type="row", zebra_stripes=True, classes="smallgrid")
            with TabPane("Maintenance"):
                yield Static("", id="m-stats", classes="keys")
                with Horizontal(classes="toolbar"):
                    for op in ("ANALYZE", "OPTIMIZE", "CHECK", "CHECKSUM", "REPAIR"):
                        yield Button(op.title(), id=f"mt-{op.lower()}", compact=True)
                yield Static("", id="m-help", classes="keys")
                yield DataTable(id="m-grid", zebra_stripes=True, classes="smallgrid")
            with TabPane("CREATE SQL"):
                yield TextArea.code_editor("", language="sql", read_only=True, id="ddl", theme="vscode_dark")
        yield Static("", id="status", classes="status")

    def on_mount(self) -> None:
        self.load()

    # ----- loading -----
    def load(self) -> None:
        d, t = self.database, self.table
        try:
            self.cols = db.columns(d, t)
            self.pk = db.primary_key(d, t)
            self.total = db.row_count(d, t)
            order = (" ORDER BY " + ", ".join(q(c) for c in self.pk)) if self.pk else ""
            names, self.rows = db.query(
                f"SELECT * FROM {q(d)}.{q(t)}{order} LIMIT %s OFFSET %s", (PAGE, self.page * PAGE))
        except Exception as e:
            self.status(err_text(e), ok=False)
            return
        grid = self.query_one("#grid", DataTable)
        grid.clear(columns=True)
        for c in self.cols:
            label = Text(c["name"], style="bold yellow" if c["name"] in self.pk else "bold")
            grid.add_column(label, key=c["name"])
        for r in self.rows:
            grid.add_row(*[show(v) for v in r])
        last = min(self.total, (self.page + 1) * PAGE)
        self.query_one("#page", Static).update(
            f" {self.page * PAGE + (1 if self.total else 0)}–{last} of {self.total} " if self.total else " 0 rows ")
        self.query_one("#prev", Button).disabled = self.page == 0
        self.query_one("#next", Button).disabled = last >= self.total
        ro = not self.pk
        for b in ("#edit", "#delete"):
            self.query_one(b, Button).disabled = ro
        if ro:
            self.status("Read-only grid: this table has no primary key, so rows can't be told apart. "
                        "Add one in Structure to edit here.", ok=None)
        self.load_structure()

    def load_structure(self) -> None:
        d, t = self.database, self.table
        fks = {f["column"]: f"{f['ref_table']}.{f['ref_column']}" for f in db.foreign_keys(d, t)}
        g = self.query_one("#colgrid", DataTable)
        g.clear(columns=True)
        g.add_columns("Column", "Type", "Null", "Key", "Default", "Extra", "Links to")
        for c in self.cols:
            key = {"PRI": "PK", "UNI": "UNIQUE", "MUL": "INDEX"}.get(c["key"], "")
            g.add_row(Text(c["name"], style="bold"), c["type"], "yes" if c["null"] else "no",
                      Text(key, style="yellow" if key == "PK" else ""), show(c["default"]) if c["default"] is not None else "",
                      c["extra"], Text(fks.get(c["name"], ""), style="magenta"))
        lines = ["[b]Indexes[/b]"]
        for ix in db.indexes(d, t):
            lines.append(f"  {ix['name']}  ({', '.join(ix['columns'])}){'  unique' if ix['unique'] else ''}")
        refs_in = [f for f in db.foreign_keys(d) if f["ref_table"] == t]
        if fks or refs_in:
            lines.append("[b]Relationships[/b]")
            for col, ref in fks.items():
                lines.append(f"  [magenta]{t}.{col} → {ref}[/magenta]")
            for f in refs_in:
                lines.append(f"  [magenta]{f['table']}.{f['column']} → {t}.{f['ref_column']}[/magenta]")
        self.query_one("#keys", Static).update("\n".join(lines))
        self.query_one("#ddl", TextArea).load_text(db.create_statement(d, t))
        self.load_keys()

    # ----- indexes, foreign keys, maintenance -----
    def load_keys(self) -> None:
        from tables_extra import fk_rows, index_rows, table_stats
        d, t = self.database, self.table
        try:
            self.ix_list, self.fk_list = index_rows(d, t), fk_rows(d, t)
        except Exception:
            self.ix_list, self.fk_list = [], []
        g = self.query_one("#ixgrid", DataTable)
        g.clear(columns=True)
        g.add_columns("Name", "Kind", "Columns", "Type", "Distinct values", "Visible")
        for ix in self.ix_list:
            g.add_row(Text(ix["name"], style="bold"), ix["kind"], ", ".join(ix["columns"]), ix["type"],
                      str(ix["card"] if ix["card"] is not None else "?"), ix["visible"])
        g = self.query_one("#fkgrid", DataTable)
        g.clear(columns=True)
        g.add_columns("Name", "Column(s)", "→ Table", "→ Column(s)", "On delete", "On update")
        for f in self.fk_list:
            g.add_row(Text(f["name"], style="bold"), f["cols"], Text(f["ref_table"], style="magenta"),
                      f["ref_cols"], f["on_delete"], f["on_update"])
        self.query_one("#m-stats", Static).update(table_stats(d, t))

    @on(Button.Pressed, "#ix-add")
    def add_index(self) -> None:
        from tables_extra import IndexScreen

        def done(sql):
            if sql:
                self.run(sql, sql.rstrip(";"))
        self.app.push_screen(IndexScreen(self.table, [c["name"] for c in self.cols]), done)

    @on(Button.Pressed, "#ix-drop")
    def drop_index(self) -> None:
        g = self.query_one("#ixgrid", DataTable)
        if not self.ix_list or g.cursor_row is None:
            return
        ix = self.ix_list[g.cursor_row]
        if ix["name"] == "PRIMARY":
            self.status("The primary key can't be dropped here (change it in Structure).", ok=False)
            return
        sql = f"ALTER TABLE {q(self.table)} DROP INDEX {q(ix['name'])}"

        def go(yes):
            if yes:
                self.run(sql + ";", sql)
        self.app.push_screen(ConfirmScreen(f"Drop index {ix['name']}?",
                                           "Data is kept; only the shortcut is removed. Queries using it may get "
                                           "slower. (A foreign key may need it — MySQL will refuse then.)",
                                           "Drop index", danger=True), go)

    @on(Button.Pressed, "#fk-add")
    def add_fk(self) -> None:
        from tables_extra import ForeignKeyScreen

        def done(sql):
            if sql:
                self.run(sql, sql.rstrip(";"))
        self.app.push_screen(ForeignKeyScreen(self.database, self.table, [c["name"] for c in self.cols]), done)

    @on(Button.Pressed, "#fk-drop")
    def drop_fk(self) -> None:
        g = self.query_one("#fkgrid", DataTable)
        if not self.fk_list or g.cursor_row is None:
            return
        fk = self.fk_list[g.cursor_row]
        sql = f"ALTER TABLE {q(self.table)} DROP FOREIGN KEY {q(fk['name'])}"

        def go(yes):
            if yes:
                self.run(sql + ";", sql)
        self.app.push_screen(ConfirmScreen(f"Drop foreign key {fk['name']}?",
                                           f"{self.table}.{fk['cols']} will no longer be checked against "
                                           f"{fk['ref_table']}. The data stays.", "Drop", danger=True), go)

    @on(Button.Pressed, "#mt-analyze, #mt-optimize, #mt-check, #mt-checksum, #mt-repair")
    def maintenance(self, event: Button.Pressed) -> None:
        from tables_extra import MAINT_HELP
        op = event.button.id[3:].upper()
        self.query_one("#m-help", Static).update(f"[b]{op} TABLE[/b] — {MAINT_HELP[op]}")
        try:
            cols, rows = db.query(f"{op} TABLE {q(self.database)}.{q(self.table)}")
        except Exception as e:
            self.status(err_text(e), ok=False)
            return
        g = self.query_one("#m-grid", DataTable)
        g.clear(columns=True)
        g.add_columns(*cols)
        g.add_rows([[show(v) for v in r] for r in rows])
        self.status(f"✓ {op} TABLE {self.table}")
        self.load_keys()

    def status(self, msg: str, ok: bool | None = True) -> None:
        style = {True: "green", False: "bold red", None: "yellow"}[ok]
        self.query_one("#status", Static).update(Text(msg, style=style))

    def run(self, sql_shown: str, sql: str, args=None, reload: bool = True) -> bool:
        try:
            n = db.execute(sql, args, self.database)
        except Exception as e:
            self.status(f"{err_text(e)}\n   while running: {sql_shown}", ok=False)
            return False
        self.status(f"✓ {sql_shown}   ({n} row{'s' if n != 1 else ''} affected)")
        if reload:
            self.load()
            self.app.refresh_db_tree()
        return True

    def where_pk(self, row: tuple) -> tuple[str, list, str]:
        names = [c["name"] for c in self.cols]
        vals = [row[names.index(k)] for k in self.pk]
        sql = " AND ".join(f"{q(k)} = %s" for k in self.pk)
        shown = " AND ".join(f"{q(k)} = {lit(v)}" for k, v in zip(self.pk, vals))
        return sql, vals, shown

    # ----- data actions -----
    @on(Button.Pressed, "#reload")
    def action_reload(self) -> None:
        self.load()
        self.status("Refreshed", ok=True)

    @on(Button.Pressed, "#prev")
    def prev_page(self) -> None:
        self.page = max(0, self.page - 1)
        self.load()

    @on(Button.Pressed, "#next")
    def next_page(self) -> None:
        self.page += 1
        self.load()

    @on(DataTable.CellHighlighted, "#grid")
    def highlighted(self, e: DataTable.CellHighlighted) -> None:
        import time
        self._hl = (e.coordinate, time.time())

    @on(DataTable.CellSelected, "#grid")
    def cell_selected(self, e: DataTable.CellSelected) -> None:
        import time
        coord, t0 = self._hl
        # first click only moves the cursor; Enter or a second click edits
        if coord == e.coordinate and time.time() - t0 > 0.3:
            self.edit_cell()

    @on(Button.Pressed, "#edit")
    def edit_cell(self) -> None:
        if not self.pk or not self.rows:
            return
        grid = self.query_one("#grid", DataTable)
        r, c = grid.cursor_coordinate
        if r >= len(self.rows):
            return
        row, col = self.rows[r], self.cols[c]
        cur = row[c]
        where, wvals, wshown = self.where_pk(row)

        def done(res):
            if res is None:
                return
            val = None if res.get("__null__") else res["v"]
            sql = f"UPDATE {q(self.table)} SET {q(col['name'])} = %s WHERE {where} LIMIT 1"
            shown = f"UPDATE {q(self.table)} SET {q(col['name'])} = {lit(val)} WHERE {wshown} LIMIT 1;"
            if self.run(shown, sql, [val, *wvals]):
                self.query_one("#grid", DataTable).move_cursor(row=r, column=c)

        self.app.push_screen(FormScreen(
            f"Edit {self.table}.{col['name']}",
            [("v", f"{col['name']}  [dim]{col['type']}[/dim]", "new value", "" if cur is None else str(cur))],
            note=f"Row where {wshown}", null_checkbox=col["null"]), done)

    @on(Button.Pressed, "#add")
    def action_add_row(self) -> None:
        fields = []
        for c in self.cols:
            if "auto_increment" in c["extra"]:
                continue
            hint = c["type"] + ("" if c["null"] else ", required") + \
                (f", default {c['default']}" if c["default"] is not None else "")
            fields.append((c["name"], f"{c['name']}  [dim]{hint}[/dim]", "leave empty for default", ""))
        if not fields:
            fields = []

        def done(res):
            if res is None:
                return
            used = {k: v for k, v in res.items() if v != ""}
            if used:
                cols = ", ".join(q(k) for k in used)
                ph = ", ".join(["%s"] * len(used))
                sql = f"INSERT INTO {q(self.table)} ({cols}) VALUES ({ph})"
                shown = f"INSERT INTO {q(self.table)} ({cols}) VALUES ({', '.join(lit(v) for v in used.values())});"
                args = list(used.values())
            else:
                sql = shown = f"INSERT INTO {q(self.table)} () VALUES ();"
                args = None
            if self.run(shown, sql, args):
                self.page = max(0, (self.total - 1) // PAGE)
                self.load()
                g = self.query_one("#grid", DataTable)
                g.move_cursor(row=g.row_count - 1)

        ai = [c["name"] for c in self.cols if "auto_increment" in c["extra"]]
        note = f"{', '.join(ai)} fills in automatically." if ai else ""
        self.app.push_screen(FormScreen(f"Add a row to {self.table}", fields, note=note, button="Add row"), done)

    @on(Button.Pressed, "#delete")
    def action_delete_row(self) -> None:
        if not self.pk or not self.rows:
            return
        r = self.query_one("#grid", DataTable).cursor_row
        if r >= len(self.rows):
            return
        where, wvals, wshown = self.where_pk(self.rows[r])
        shown = f"DELETE FROM {q(self.table)} WHERE {wshown} LIMIT 1;"

        def done(yes):
            if yes:
                self.run(shown, f"DELETE FROM {q(self.table)} WHERE {where} LIMIT 1", wvals)

        self.app.push_screen(ConfirmScreen("Delete this row?", shown, "Delete", danger=True), done)

    @on(Button.Pressed, "#export")
    def export(self) -> None:
        self.app.export_table_csv(self.database, self.table)

    @on(Button.Pressed, "#import")
    def import_csv(self) -> None:
        self.app.import_csv(self.database, into=self.table)

    # ----- structure actions -----
    def refs(self) -> list[str]:
        out = []
        for t, _ in db.tables(self.database):
            for k in db.primary_key(self.database, t):
                out.append(f"{t}.{k}")
        return out

    @on(Button.Pressed, "#addcol")
    def add_col(self) -> None:
        def done(c):
            if not c:
                return
            sql = f"ALTER TABLE {q(self.table)} ADD COLUMN {db.column_sql(c)}"
            if c.get("pk"):
                sql += f", ADD PRIMARY KEY ({q(c['name'])})"
            if c.get("ref"):
                rt, rc = c["ref"].split(".", 1)
                sql += f", ADD FOREIGN KEY ({q(c['name'])}) REFERENCES {q(rt)}({q(rc)})"
            self.run(sql + ";", sql)
        self.app.push_screen(ColumnScreen(None, self.refs()), done)

    def selected_col(self) -> dict | None:
        i = self.query_one("#colgrid", DataTable).cursor_row
        return self.cols[i] if 0 <= i < len(self.cols) else None

    @on(Button.Pressed, "#editcol")
    @on(DataTable.RowSelected, "#colgrid")
    def edit_col(self) -> None:
        c = self.selected_col()
        if not c:
            return
        old = c["name"]
        start = dict(name=old, type=c["type"], nn=not c["null"], ai="auto_increment" in c["extra"],
                     unique=c["key"] == "UNI", pk=c["key"] == "PRI",
                     default="" if c["default"] is None else str(c["default"]), ref="")

        def done(n):
            if not n:
                return
            n["pk"] = start["pk"]
            n["unique"] = n["unique"] and not start["unique"]  # don't add a 2nd unique index
            sql = f"ALTER TABLE {q(self.table)} CHANGE COLUMN {q(old)} {db.column_sql({**n, 'pk': False, 'nn': n['nn'] or start['pk']})}"
            self.run(sql + ";", sql)
        self.app.push_screen(ColumnScreen(start, [], editing=True), done)

    @on(Button.Pressed, "#dropcol")
    def drop_col(self) -> None:
        c = self.selected_col()
        if not c:
            return
        sql = f"ALTER TABLE {q(self.table)} DROP COLUMN {q(c['name'])}"
        self.app.push_screen(ConfirmScreen(f"Drop column {c['name']}?",
                                           f"{sql};\n\nAll values in this column are lost.", "Drop column", danger=True),
                             lambda yes: yes and self.run(sql + ";", sql))

    @on(Button.Pressed, "#rename")
    def rename(self) -> None:
        def done(res):
            if not res or not res["n"].strip() or res["n"].strip() == self.table:
                return
            new = res["n"].strip()
            sql = f"RENAME TABLE {q(self.table)} TO {q(new)}"
            if self.run(sql + ";", sql, reload=False):
                self.app.refresh_db_tree()
                self.app.close_pane(self.id)
                self.app.open_table(self.database, new)
        self.app.push_screen(FormScreen("Rename table", [("n", "New name", "", self.table)], button="Rename"), done)

    @on(Button.Pressed, "#truncate")
    def truncate(self) -> None:
        sql = f"TRUNCATE TABLE {q(self.table)}"
        self.app.push_screen(ConfirmScreen(f"Empty {self.table}?",
                                           f"{sql};\n\nDeletes every row and resets AUTO_INCREMENT. The table itself stays.",
                                           "Empty table", danger=True),
                             lambda yes: yes and self.run(sql + ";", sql))

    @on(Button.Pressed, "#droptable")
    def drop_table(self) -> None:
        sql = f"DROP TABLE {q(self.table)}"

        def done(yes):
            if yes and self.run(sql + ";", sql, reload=False):
                self.app.refresh_db_tree()
                self.app.notify(f"Table {self.table} deleted")
                self.app.close_pane(self.id)
        self.app.push_screen(ConfirmScreen(f"Delete table {self.table}?",
                                           f"{sql};\n\nThe table and all its rows are gone for good.",
                                           "Delete table", danger=True, type_to_confirm=self.table), done)


class ERPane(TabPane):
    """Text ER diagram: a box per table, and the links between them."""

    def __init__(self, database: str) -> None:
        super().__init__(f"◇ ER {database}", id=pane_id("er", database))
        self.database = database

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar"):
            yield Button("↻ Refresh", id="er-refresh", compact=True)
            yield Button("＋ Table…", id="er-table", compact=True)
            yield Button("＋ Relationship…", id="er-rel", compact=True)
            yield Button("✕ Relationship…", id="er-unrel", compact=True)
            yield Button("🖼 Picture", id="er-picture", compact=True, tooltip="Open the diagram sharp, as a picture in Preview")
            yield Button("⤓ Export…", id="er-export", compact=True, tooltip="Model as .sql, or the diagram as PNG / PDF / SVG")
            yield Button("⊞ Auto layout", id="er-auto", compact=True, tooltip="Put every table back in a tidy grid")
        from er_canvas import ERCanvas, legend
        yield Static(legend(), classes="r-note")
        with ScrollableContainer(id="er-scroll"):
            yield ERCanvas(f"{db.ACTIVE['id']}:{self.database}", id="er-canvas")
            yield Static(id="er")

    def on_mount(self) -> None:
        self.call_after_refresh(self.draw)

    @on(Button.Pressed, "#er-auto")
    def auto_layout(self) -> None:
        self.draw(relayout=True)

    @on(Button.Pressed, "#er-table")
    def er_new_table(self) -> None:
        self.app.new_table(self.database)

    @on(Button.Pressed, "#er-rel")
    def er_new_rel(self) -> None:
        from tables_extra import ForeignKeyScreen

        def done(sql):
            if not sql:
                return
            try:
                db.execute(sql, db=self.database)
                self.app.notify("✓ " + sql)
            except Exception as e:
                self.app.notify(err_text(e), severity="error", timeout=12)
            self.draw()
            self.app.refresh_db_tree()
        self.app.push_screen(ForeignKeyScreen(self.database, None, []), done)

    @on(Button.Pressed, "#er-unrel")
    def er_drop_rel(self) -> None:
        fks: dict[str, dict] = {}
        for f in db.foreign_keys(self.database):
            fks.setdefault(f"{f['table']}.{f['name']}", f)
        if not fks:
            self.app.notify("There are no relationships in this database", severity="warning")
            return

        def picked(key):
            if not key:
                return
            f = fks[key]
            try:
                db.execute(f"ALTER TABLE {q(f['table'])} DROP FOREIGN KEY {q(f['name'])}", db=self.database)
                self.app.notify(f"✓ Removed {f['table']}.{f['column']} → {f['ref_table']}")
            except Exception as e:
                self.app.notify(err_text(e), severity="error")
            self.draw()
            self.app.refresh_db_tree()
        from editor_tools import PickScreen
        self.app.push_screen(PickScreen("Remove which relationship? (the data stays)",
                                        [(k, f"{f['table']}.{f['column']} → {f['ref_table']}.{f['ref_column']}")
                                         for k, f in fks.items()]), picked)

    @on(Button.Pressed, "#er-picture")
    def er_picture(self) -> None:
        import er_export
        from er_canvas import ERCanvas
        c = self.query_one("#er-canvas", ERCanvas)
        er_export.show_picture(self.app, c.boxes, c.fks, f"Database: {self.database}", f"{self.database}-diagram")

    @on(Button.Pressed, "#er-export")
    def er_export(self) -> None:
        import er_export
        from editor_tools import PickScreen
        items = [("sql", "SQL model (.sql) — CREATE statements for every table")] + er_export.formats()

        def picked(fmt: str | None) -> None:
            if fmt == "sql":
                self.er_export_sql()
            elif fmt:
                self.er_export_image(fmt)
        self.app.push_screen(PickScreen(f"Export the diagram of {self.database}", items), picked)

    def er_export_image(self, fmt: str) -> None:
        import er_export
        from er_canvas import ERCanvas
        canvas = self.query_one("#er-canvas", ERCanvas)

        def save(path: str) -> None:
            try:
                out = er_export.save(path, fmt, canvas.boxes, canvas.fks, f"Database: {self.database}")
            except Exception as e:
                self.app.notify(f"Couldn't save the picture: {e}", severity="error", timeout=8)
                return
            self.app.notify(f"Saved the diagram to {out.rsplit('/', 1)[-1]}")
        self.app.finder("save", save, f"Save the diagram of {self.database}", f"{self.database}-diagram.{fmt}")

    def er_export_sql(self) -> None:
        def save(path: str) -> None:
            if not path.lower().endswith(".sql"):
                path += ".sql"
            with open(path, "w") as f:
                f.write(db.model_sql(self.database))
            self.app.notify(f"Saved the model of {self.database} to {path.rsplit('/', 1)[-1]}")
        self.app.finder("save", save, f"Save the structure of {self.database}", f"{self.database}-model.sql")

    @on(Button.Pressed, "#er-refresh")
    def draw(self, relayout: bool = False) -> None:
        from er_canvas import ERCanvas
        d = self.database
        try:
            tabs = [t for t, ty in db.tables(d) if ty == "BASE TABLE"]
            fks = db.foreign_keys(d)
        except Exception as e:
            self.query_one("#er", Static).update(Text(err_text(e), style="red"))
            return
        canvas = self.query_one("#er-canvas", ERCanvas)
        if not tabs:
            canvas.set_model({}, [], 80)
            self.query_one("#er", Static).update(Text("No tables yet. Create one with ＋ Table.", style="dim"))
            return
        fk_cols = {(f["table"], f["column"]) for f in fks}
        model = {}
        for t in tabs:
            model[t] = [("PK" if c["key"] == "PRI" else ("FK" if (t, c["name"]) in fk_cols else "  "),
                         c["name"], c["type"]) for c in db.columns(d, t)]
        canvas.set_model(model, fks, max(60, (self.size.width or 120) - 4), relayout=relayout)
        out = Text()
        if fks:
            out.append("\nRelationships\n", style="bold")
            for f in fks:
                out.append(f"  {f['table']}.{f['column']}", style="magenta")
                out.append("  ──▶  ")
                out.append(f"{f['ref_table']}.{f['ref_column']}", style="yellow")
                out.append(f"   (many {f['table']} rows → one {f['ref_table']} row)\n", style="dim")
        else:
            out.append("\nNo relationships yet. Add a column that ‘Links to’ another table to connect them.\n",
                       style="dim")
        self.query_one("#er", Static).update(out)


LEVEL_OPTIONS = [(label, key) for key, (label, _) in db.ACCESS_LEVELS.items()]


class UserScreen(ModalScreen[dict | None]):
    """Create a new MySQL user."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, databases: list[str]) -> None:
        super().__init__()
        self.databases = databases

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static("[b]New user[/b]")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("User name")
                    yield Input(placeholder="e.g. student", id="u-name")
                with Vertical():
                    yield Label("Can log in from")
                    yield Select([("This Mac only (localhost)", "localhost"),
                                  ("Any computer (%)", "%")], allow_blank=False, value="localhost", id="u-host")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Password")
                    yield Input(password=True, id="u-pw")
                with Vertical():
                    yield Label("Password again")
                    yield Input(password=True, id="u-pw2")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Access to")
                    yield Select([("All databases", "*")] + [(d, d) for d in self.databases] +
                                 [("No databases yet", "")], allow_blank=False, value=self.databases[0]
                                 if self.databases else "*", id="u-db")
                with Vertical():
                    yield Label("Allowed to")
                    yield Select(LEVEL_OPTIONS, allow_blank=False, value="write", id="u-level")
            yield Static("", id="u-sql", classes="msg")
            with Horizontal(classes="buttons"):
                yield Button("Create user", variant="success", id="ok")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#u-name", Input).focus()
        self.preview()

    def values(self) -> dict:
        return dict(user=self.query_one("#u-name", Input).value.strip(),
                    host=self.query_one("#u-host", Select).value,
                    pw=self.query_one("#u-pw", Input).value,
                    pw2=self.query_one("#u-pw2", Input).value,
                    db=self.query_one("#u-db", Select).value,
                    level=self.query_one("#u-level", Select).value)

    @on(Input.Changed)
    @on(Select.Changed)
    def preview(self) -> None:
        v = self.values()
        who = f"'{v['user'] or 'name'}'@'{v['host']}'"
        lines = [f"CREATE USER {who} IDENTIFIED BY '••••••';"]
        if v["db"] != "":
            target = "*.*" if v["db"] == "*" else f"`{v['db']}`.*"
            lines.append(f"GRANT {db.ACCESS_LEVELS[v['level']][1]} ON {target} TO {who};")
        self.query_one("#u-sql", Static).update(Text("SQL this will run:\n" + "\n".join(lines)))

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        v = self.values()
        if not v["user"]:
            self.notify("Give the user a name", severity="warning")
        elif not v["pw"]:
            self.notify("Give the user a password", severity="warning")
        elif v["pw"] != v["pw2"]:
            self.notify("The two passwords don't match", severity="warning")
        else:
            self.dismiss(v)

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class PasswordScreen(ModalScreen[dict | None]):
    """Set or change one user's password."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, user: str, host: str) -> None:
        super().__init__()
        self.user, self.host = user, host
        self.is_root = user == "root"

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]Password for {self.user}@{self.host}[/b]")
            yield Label("New password")
            yield Input(password=True, id="p-pw")
            yield Label("New password again")
            yield Input(password=True, id="p-pw2")
            with Horizontal(classes="checks"):
                yield Checkbox("Show", id="p-show")
                if self.is_root:
                    yield Checkbox("Remove the password (no password)", id="p-none")
            if self.is_root:
                yield Checkbox("Remember it on this Mac (~/.my.cnf)", True, id="p-remember")
                yield Static(Text("Remembering it keeps sql, mysql and backups logging in by themselves. "
                                  "Without it, this app and `mysql -u root` stop working until "
                                  "you type the password. JDK's database connection needs the new password "
                                  "entered once too."), classes="msg")
            yield Static(Text(f"SQL: ALTER USER '{self.user}'@'{self.host}' IDENTIFIED BY '••••••';"),
                         classes="msg")
            with Horizontal(classes="buttons"):
                yield Button("Set password", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#p-pw", Input).focus()

    @on(Checkbox.Changed, "#p-show")
    def show_pw(self, e: Checkbox.Changed) -> None:
        for i in self.query(Input):
            i.password = not e.value

    @on(Checkbox.Changed, "#p-none")
    def no_pw(self, e: Checkbox.Changed) -> None:
        for i in self.query(Input):
            i.disabled = e.value

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        none = self.is_root and self.query_one("#p-none", Checkbox).value
        pw = "" if none else self.query_one("#p-pw", Input).value
        if not none:
            if not pw:
                self.notify("Type a password", severity="warning")
                return
            if pw != self.query_one("#p-pw2", Input).value:
                self.notify("The two passwords don't match", severity="warning")
                return
            problem = db.password_problem(pw) if self.is_root else None
            if problem:
                self.notify(problem, severity="warning")
                return
        remember = self.is_root and self.query_one("#p-remember", Checkbox).value
        self.dismiss(dict(pw=pw, remember=remember))

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class AccessScreen(ModalScreen[dict | None]):
    """See what a user can do, and give or take away access to a database."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]

    def __init__(self, user: str, host: str, databases: list[str]) -> None:
        super().__init__()
        self.user, self.host, self.databases = user, host, databases

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]Access for {self.user}@{self.host}[/b]")
            yield Label("Right now")
            yield Static(id="a-now", classes="msg")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Database")
                    yield Select([("All databases", "*")] + [(d, d) for d in self.databases],
                                 allow_blank=False, value=self.databases[0] if self.databases else "*", id="a-db")
                with Vertical():
                    yield Label("Allowed to")
                    yield Select(LEVEL_OPTIONS, allow_blank=False, value="write", id="a-level")
            with Horizontal(classes="buttons"):
                yield Button("Give access", variant="success", id="grant")
                yield Button("Take away access", variant="error", id="revoke")
                yield Button("Close", id="cancel")

    def on_mount(self) -> None:
        self.show_now()

    def show_now(self) -> None:
        try:
            g = db.grants(self.user, self.host)
        except Exception as e:
            g = [err_text(e)]
        self.query_one("#a-now", Static).update(Text("\n".join(g)))

    def pick(self) -> tuple[str, str]:
        d = self.query_one("#a-db", Select).value
        return ("*.*" if d == "*" else f"{q(d)}.*"), self.query_one("#a-level", Select).value

    @on(Button.Pressed, "#grant")
    def grant(self) -> None:
        target, level = self.pick()
        self.dismiss(dict(action="grant", target=target, privs=db.ACCESS_LEVELS[level][1]))

    @on(Button.Pressed, "#revoke")
    def revoke(self) -> None:
        target, _ = self.pick()
        self.dismiss(dict(action="revoke", target=target))

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class ServerPane(TabPane):
    def __init__(self) -> None:
        super().__init__("⚙ Server", id="server-pane")
        self.user_rows: list[dict] = []

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar"):
            yield Button("↻ Refresh", id="srv-refresh", compact=True)
            yield Button("▶ Start", id="m-start", compact=True, variant="success")
            yield Button("■ Stop", id="m-stop", compact=True, variant="error")
            yield Button("⟳ Restart", id="m-restart", compact=True)
            yield Button("⚙ Options file (my.cnf)…", id="m-config", compact=True)
            yield Button("📜 Logs…", id="m-log", compact=True, tooltip="Error, slow query and general logs")
            yield Button("🔁 Replication…", id="m-repl", compact=True,
                         tooltip="Set up a replica, create a replication user, start / stop replication")
        with VerticalScroll():
            yield Static(id="srv-mgmt", classes="status")
            yield Static(id="srv-info")
            yield Label("[b]Databases[/b]  [dim]open one from the 🗄 Database tab on the left[/dim]")
            yield DataTable(id="srv-dbs", zebra_stripes=True, cursor_type="row")
            yield Label("[b]Users & passwords[/b]  [dim]click a user, then a button[/dim]")
            with Horizontal(classes="toolbar"):
                yield Button("＋ New user", id="u-new", compact=True)
                yield Button("🔑 Set password", id="u-pw", compact=True)
                yield Button("Access…", id="u-access", compact=True)
                yield Button("Lock / unlock", id="u-lock", compact=True)
                yield Button("Limits & expiry…", id="u-limits", compact=True)
                yield Button("Roles…", id="u-roles", compact=True)
                yield Button("＋ New role", id="u-newrole", compact=True)
                yield Button("✕ Delete", id="u-drop", compact=True, variant="error")
            yield DataTable(id="srv-users", zebra_stripes=True, cursor_type="row")
            yield Static("", id="u-status", classes="status")
            yield Label("[b]Connections right now[/b]  [dim]click one, then Kill[/dim]")
            with Horizontal(classes="toolbar"):
                yield Button("■ Kill query (stop what it's running)", id="k-query", compact=True)
                yield Button("✕ Kill connection (disconnect it)", id="k-conn", compact=True, variant="error")
            yield DataTable(id="srv-procs", zebra_stripes=True, cursor_type="row")
            yield Static("", id="k-status", classes="status")

    def on_mount(self) -> None:
        none = db.ACTIVE["mgmt"]["kind"] == "none"
        for b in ("#m-start", "#m-stop", "#m-restart", "#m-config"):
            self.query_one(b, Button).display = not none
        self.load()

    def mgmt_note(self, msg: str, ok: bool = True) -> None:
        self.query_one("#srv-mgmt", Static).update(Text(msg, style="green" if ok else "red"))

    @on(Button.Pressed, "#m-start")
    @on(Button.Pressed, "#m-restart")
    def server_cmd(self, event: Button.Pressed) -> None:
        self.mgmt_note(f"Running {event.button.id[2:]}…")
        self.mgmt_worker(event.button.id[2:])

    @on(Button.Pressed, "#m-stop")
    def server_stop(self) -> None:
        def go(yes):
            if yes:
                self.mgmt_note("Stopping…")
                self.mgmt_worker("stop")
        self.app.push_screen(ConfirmScreen(
            f"Stop {db.ACTIVE['name']}?", "Every program using this MySQL server gets disconnected "
            "(including JDK's database panel). Press ▶ Start to bring it back.", "Stop server", danger=True), go)

    @work(thread=True, exclusive=True, group="mgmt")
    def mgmt_worker(self, which: str) -> None:
        import time
        from conn_ui import mgmt_run
        ok, out = mgmt_run(db.ACTIVE, which)
        if ok and which != "stop":
            for _ in range(30):  # wait until MySQL answers again
                try:
                    db.query("SELECT 1")
                    break
                except Exception:
                    time.sleep(0.5)
        self.app.call_from_thread(self.mgmt_note, out[-400:] or f"{which}: done", ok)
        self.app.call_from_thread(self.load)
        self.app.call_from_thread(self.app.refresh_db_tree)

    @on(Button.Pressed, "#m-config")
    def open_config(self) -> None:
        from options import OptionsPane
        work = self.app.query_one("#work")
        if work.query("#options-pane"):
            work.active = "options-pane"
        else:
            self.app.run_worker(self.app._open_pane(OptionsPane()))

    @on(Button.Pressed, "#m-repl")
    def replication(self) -> None:
        import replication
        replication.open_menu(self.app, self.load)

    @on(Button.Pressed, "#m-log")
    def open_log(self) -> None:
        from serverlogs import LogsPane
        work = self.app.query_one("#work")
        if work.query("#logs-pane"):
            work.active = "logs-pane"
        else:
            self.app.run_worker(self.app._open_pane(LogsPane()))

    @on(Button.Pressed, "#srv-refresh")
    def load(self) -> None:
        try:
            import server_status
            try:
                info = server_status.render()
            except Exception as e:  # e.g. a user without permission to read some variables
                info = Text("Server status: " + err_text(e), style="red")
            self.query_one("#srv-info", Static).update(info)
            self.fill("#srv-dbs", *db.query(
                "SELECT s.SCHEMA_NAME AS `database`, COUNT(t.TABLE_NAME) AS tables, "
                "CONCAT(ROUND(COALESCE(SUM(t.DATA_LENGTH+t.INDEX_LENGTH),0)/1024,1),' KB') AS size, "
                "IF(s.SCHEMA_NAME IN ('information_schema','performance_schema','mysql','sys'),"
                "'MySQL system (leave alone)','yours') AS kind "
                "FROM information_schema.SCHEMATA s LEFT JOIN information_schema.TABLES t "
                "ON t.TABLE_SCHEMA=s.SCHEMA_NAME GROUP BY s.SCHEMA_NAME "
                "ORDER BY kind DESC, s.SCHEMA_NAME"))
            self.load_users()
            self.fill("#srv-procs", *db.query(
                "SELECT ID, USER, HOST, DB, COMMAND, TIME AS seconds, LEFT(COALESCE(INFO,''),60) AS query "
                "FROM information_schema.PROCESSLIST ORDER BY ID"))
        except Exception as e:
            self.query_one("#srv-info", Static).update(Text(err_text(e) + "\nIs MySQL running? Press ▶ Start above.",
                                                            style="red"))

    @on(Button.Pressed, "#k-query, #k-conn")
    def kill(self, event: Button.Pressed) -> None:
        g = self.query_one("#srv-procs", DataTable)
        if g.cursor_row is None or not g.row_count:
            return
        row = g.get_row_at(g.cursor_row)
        pid, user, cmd = str(row[0]), str(row[1]), str(row[4])
        what = "QUERY " if event.button.id == "k-query" else ""
        st = self.query_one("#k-status", Static)
        if user in ("event_scheduler", "system user") or cmd == "Daemon":
            st.update(Text(f"{pid} is MySQL's own background thread — leave it alone.", style="red"))
            return

        def go(yes):
            if not yes:
                return
            try:
                db.execute(f"KILL {what}{int(pid)}")
                st.update(Text(f"✓ KILL {what}{pid}", style="green"))
            except Exception as e:
                st.update(Text(err_text(e), style="red"))
            self.load()
        if what:
            go(True)
        else:
            self.app.push_screen(ConfirmScreen(f"Disconnect connection {pid} ({user})?",
                                               "Its unfinished transaction is rolled back. The program using it "
                                               "will get 'Lost connection'.", "Kill connection", danger=True), go)

    def load_users(self) -> None:
        self.user_rows = [u for u in db.users() if not u["system"]]
        g = self.query_one("#srv-users", DataTable)
        keep = g.cursor_row
        g.clear(columns=True)
        g.add_columns("User", "Kind", "Logs in from", "Password", "Locked", "Can use", "Roles")
        from accounts import roles_of
        for u in self.user_rows:
            try:
                rl = ", ".join(r for r, _ in roles_of(u["user"], u["host"]))
            except Exception:
                rl = ""
            if u.get("role"):
                try:
                    access = db.access_summary(u["user"], u["host"])
                except Exception:
                    access = "?"
                g.add_row(Text(u["user"], style="bold magenta"), Text("role", style="magenta"), "—", "—", "—",
                          access, rl)
                continue
            pw = Text("set ✓", style="green") if u["has_pw"] else Text("none", style="yellow")
            where = "this Mac" if u["host"] in ("localhost", "127.0.0.1", "::1") else \
                ("any computer" if u["host"] == "%" else u["host"])
            try:
                access = db.access_summary(u["user"], u["host"])
            except Exception:
                access = "?"
            g.add_row(Text(u["user"], style="bold"), "user", f"{where} ({u['host']})", pw,
                      Text("locked", style="red") if u["locked"] else "no", access, Text(rl, style="magenta"))
        if self.user_rows:
            g.move_cursor(row=min(max(keep, 0), len(self.user_rows) - 1))

    def fill(self, sel: str, cols, rows) -> None:
        g = self.query_one(sel, DataTable)
        g.clear(columns=True)
        g.add_columns(*cols)
        for r in rows:
            g.add_row(*[show(x) for x in r])

    # ----- user actions -----
    def user_status(self, msg: str, ok: bool = True) -> None:
        self.query_one("#u-status", Static).update(Text(msg, style="green" if ok else "bold red"))

    def selected(self) -> dict | None:
        i = self.query_one("#srv-users", DataTable).cursor_row
        if 0 <= i < len(self.user_rows):
            return self.user_rows[i]
        self.user_status("Click a user in the list first.", ok=False)
        return None

    def do(self, shown: str, sql: str, args=None) -> bool:
        try:
            db.execute(sql, args)
        except Exception as e:
            self.user_status(f"{err_text(e)}\n   while running: {shown}", ok=False)
            return False
        self.user_status(f"✓ {shown}")
        self.load_users()
        return True

    def run_all(self, stmts: list[str]) -> None:
        for sql in stmts:
            try:
                db.execute(sql)
            except Exception as e:
                self.user_status(f"{err_text(e)}\n   while running: {sql};", ok=False)
                self.load_users()
                return
        self.user_status("✓ " + ";\n✓ ".join(stmts) + ";")
        self.load_users()

    @on(Button.Pressed, "#u-limits")
    def edit_limits(self) -> None:
        from accounts import LimitsScreen
        u = self.selected()
        if not u:
            return
        if u.get("role"):
            self.user_status("Roles can't log in, so limits don't apply. Pick a user.", ok=False)
            return
        if u["user"] == "root":
            self.user_status("Limiting root could lock you out of MySQL, so this app won't do it.", ok=False)
            return
        self.app.push_screen(LimitsScreen(u["user"], u["host"]), lambda st: st and self.run_all(st))

    @on(Button.Pressed, "#u-roles")
    def edit_roles(self) -> None:
        from accounts import RolesScreen
        u = self.selected()
        if not u:
            return
        self.app.push_screen(RolesScreen(u["user"], u["host"]), lambda st: st and self.run_all(st))

    @on(Button.Pressed, "#u-newrole")
    def new_role(self) -> None:
        from accounts import NameScreen
        self.app.push_screen(NameScreen("New role", "e.g. reader, writer, developer. Then select it and press "
                                        "Access… to give it permissions, and Roles… on a user to hand it out."),
                             lambda name: name and self.run_all([f"CREATE ROLE '{name}'"]))

    @on(Button.Pressed, "#u-new")
    def new_user(self) -> None:
        def done(v):
            if not v:
                return
            who = f"'{v['user']}'@'{v['host']}'"
            if not self.do(f"CREATE USER {who} IDENTIFIED BY '••••••';",
                           "CREATE USER %s@%s IDENTIFIED BY %s", (v["user"], v["host"], v["pw"])):
                return
            if v["db"] != "":
                target = "*.*" if v["db"] == "*" else f"{q(v['db'])}.*"
                privs = db.ACCESS_LEVELS[v["level"]][1]
                self.do(f"GRANT {privs} ON {target} TO {who};",
                        f"GRANT {privs} ON {target} TO %s@%s", (v["user"], v["host"]))
        self.app.push_screen(UserScreen(db.databases()), done)

    @on(Button.Pressed, "#u-pw")
    def set_password(self) -> None:
        u = self.selected()
        if not u:
            return
        if u.get("role"):
            self.user_status("That's a role, not a login — roles have no password and can't log in.", ok=False)
            return
        is_me = u["user"] == "root" and u["host"] == "localhost"

        def done(v):
            if not v:
                return
            who = f"'{u['user']}'@'{u['host']}'"
            shown = f"ALTER USER {who} IDENTIFIED BY '••••••';" if v["pw"] else f"ALTER USER {who} IDENTIFIED BY '';"
            if not self.do(shown, "ALTER USER %s@%s IDENTIFIED BY %s", (u["user"], u["host"], v["pw"])):
                return
            a = db.ACTIVE
            if u["user"] == a["user"] and (u["host"] == "%" or cx.is_local(a) == (u["host"] == "localhost")):
                db._PW[a["id"]] = v["pw"]
                if cx.get_password(a["id"]) is not None:
                    cx.set_password(a["id"], v["pw"])
            if is_me and v["remember"]:
                try:
                    db.remember_root_password(v["pw"])
                    self.user_status(f"✓ {shown}\n✓ Saved in ~/.my.cnf (only you can read it) — sql, mysql and backups "
                                "keep working. Update JDK's database connection with the new password.")
                except OSError as e:
                    self.user_status(f"Password changed, but saving ~/.my.cnf failed: {e}", ok=False)
            elif is_me:
                self.user_status(f"✓ {shown}\nNot remembered: run mysql with -p from now on. "
                            "This app can't log in again until the password is in ~/.my.cnf.")
        self.app.push_screen(PasswordScreen(u["user"], u["host"]), done)

    @on(Button.Pressed, "#u-access")
    def edit_access(self) -> None:
        u = self.selected()
        if not u:
            return

        def done(v):
            if not v:
                return
            who = f"'{u['user']}'@'{u['host']}'"
            if v["action"] == "grant":
                self.do(f"GRANT {v['privs']} ON {v['target']} TO {who};",
                        f"GRANT {v['privs']} ON {v['target']} TO %s@%s", (u["user"], u["host"]))
            else:
                self.do(f"REVOKE ALL PRIVILEGES ON {v['target']} FROM {who};",
                        f"REVOKE ALL PRIVILEGES ON {v['target']} FROM %s@%s", (u["user"], u["host"]))
        self.app.push_screen(AccessScreen(u["user"], u["host"], db.databases()), done)

    @on(Button.Pressed, "#u-lock")
    def toggle_lock(self) -> None:
        u = self.selected()
        if not u:
            return
        if u.get("role"):
            self.user_status("That's a role, not a login — roles have no password and can't log in.", ok=False)
            return
        if u["user"] == "root" and not u["locked"]:
            self.user_status("Locking root would lock you out of MySQL, so this app won't do it.", ok=False)
            return
        word = "UNLOCK" if u["locked"] else "LOCK"
        self.do(f"ALTER USER '{u['user']}'@'{u['host']}' ACCOUNT {word};",
                f"ALTER USER %s@%s ACCOUNT {word}", (u["user"], u["host"]))

    @on(Button.Pressed, "#u-drop")
    def drop_user(self) -> None:
        u = self.selected()
        if not u:
            return
        if u["user"] == "root":
            self.user_status("Deleting root would lock you out of MySQL, so this app won't do it.", ok=False)
            return
        shown = f"DROP USER '{u['user']}'@'{u['host']}';"
        self.app.push_screen(
            ConfirmScreen(f"Delete user {u['user']}?", f"{shown}\n\nThey can't log in any more. "
                          "Their databases and data stay.", "Delete user", danger=True,
                          type_to_confirm=u["user"]),
            lambda yes: yes and self.do(shown, "DROP USER %s@%s", (u["user"], u["host"])))


# =====================================================================
#  Views, procedures, functions, triggers, events
# =====================================================================

OBJECT_HELP = {
    "VIEW": "A saved SELECT you can query like a table:  SELECT * FROM view_name;",
    "PROCEDURE": "A saved program. Run it with  CALL name(args);  — can run many statements.",
    "FUNCTION": "Returns one value; use it inside queries:  SELECT name(args);",
    "TRIGGER": "Runs by itself BEFORE/AFTER INSERT, UPDATE or DELETE on a table. NEW.col / OLD.col are the row.",
    "EVENT": "Runs on a schedule (like a timer) inside MySQL. Needs event_scheduler=ON (it is on).",
}


def object_template(kind: str, table: str) -> str:
    return {
        "VIEW": f"CREATE VIEW new_view AS\nSELECT *\nFROM {table};",
        "PROCEDURE": "CREATE PROCEDURE new_procedure(IN p_min INT)\nBEGIN\n"
                     f"    SELECT * FROM {table} LIMIT p_min;\nEND",
        "FUNCTION": "CREATE FUNCTION new_function(x DECIMAL(10,2))\nRETURNS DECIMAL(10,2)\nDETERMINISTIC\n"
                    "BEGIN\n    RETURN x * 1.18;  -- e.g. add 18% tax\nEND",
        "TRIGGER": f"CREATE TRIGGER new_trigger\nBEFORE INSERT ON {table}\nFOR EACH ROW\nBEGIN\n"
                   "    -- NEW.column is the row being inserted, e.g.\n    -- SET NEW.name = TRIM(NEW.name);\nEND",
        "EVENT": "CREATE EVENT new_event\nON SCHEDULE EVERY 1 DAY\nDO\n"
                 f"    DELETE FROM {table} WHERE 1 = 0;  -- your cleanup here",
    }[kind]


class ObjectPane(TabPane):
    def __init__(self, database: str, kind: str, name: str | None) -> None:
        icon = OBJECT_KINDS[kind][0]
        super().__init__(f"{icon} {name or 'new ' + kind.lower()}", id=pane_id("o", database, kind, name or f"+new{time.time_ns()}"))
        self.database, self.kind, self.obj_name = database, kind, name
        self.original = ""

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar"):
            yield Button("✓ Apply", id="o-apply", compact=True, variant="success")
            yield Button("↺ Revert", id="o-revert", compact=True)
            if self.kind == "VIEW":
                yield Button("▦ Show data", id="o-data", compact=True)
            if self.kind in ("PROCEDURE", "FUNCTION", "VIEW"):
                yield Button("✎ Use it in the editor", id="o-use", compact=True)
            if self.obj_name:
                yield Button("🗑 Drop", id="o-drop", compact=True, variant="error")
        yield Static(Text(f"{self.kind.title()} in {self.database}.  " + OBJECT_HELP[self.kind], style="dim"),
                     classes="status")
        yield TextArea.code_editor("", language="sql", theme="vscode_dark", id="o-sql", classes="osql")
        yield Static("", id="o-status", classes="status")

    def on_mount(self) -> None:
        self.load_definition()

    def load_definition(self) -> None:
        if self.obj_name:
            self.original = db.object_definition(self.database, self.kind, self.obj_name)
        else:
            tabs = [t for t, ty in db.tables(self.database) if ty != "VIEW"]
            self.original = object_template(self.kind, q(tabs[0]) if tabs else "some_table")
        self.query_one("#o-sql", TextArea).load_text(self.original)

    @on(Button.Pressed, "#o-revert")
    def revert(self) -> None:
        self.load_definition()

    def status(self, msg: str, ok: bool = True) -> None:
        self.query_one("#o-status", Static).update(Text(msg, style="green" if ok else "red"))

    @on(Button.Pressed, "#o-apply")
    def apply(self) -> None:
        from editor_tools import split_sql
        text = self.query_one("#o-sql", TextArea).text.strip()
        if self.kind == "VIEW" or re.match(r"DELIMITER\b", text, re.I):
            stmts = [st for _, _, st in split_sql(text)]       # normal ; splitting / DELIMITER blocks
        else:
            stmts = [text.rstrip(";").rstrip()]                # body contains ; — keep it whole
        if len(stmts) != 1:
            self.status("Put exactly one CREATE statement here.", ok=False)
            return
        new_sql = stmts[0]
        try:
            name = db.apply_object(self.database, self.kind, self.obj_name, self.original if self.obj_name else None,
                                   new_sql)
        except Exception as e:
            self.status(err_text(e) + ("\nThe old version was put back." if self.obj_name else ""), ok=False)
            return
        self.obj_name = name
        self.original = db.object_definition(self.database, self.kind, name)
        self.query_one("#o-sql", TextArea).load_text(self.original)
        self.status(f"✓ Saved {self.kind.lower()} {name}")
        try:
            self.app.query_one("#work", TabbedContent).get_tab(self.id).label = f"{OBJECT_KINDS[self.kind][0]} {name}"
        except Exception:
            pass
        self.app.refresh_db_tree()

    @on(Button.Pressed, "#o-drop")
    def drop_object(self) -> None:
        def go(yes):
            if not yes:
                return
            try:
                db.execute(f"DROP {self.kind} {q(self.database)}.{q(self.obj_name)}")
            except Exception as e:
                self.status(err_text(e), ok=False)
                return
            self.app.notify(f"Dropped {self.kind.lower()} {self.obj_name}")
            self.app.refresh_db_tree()
            self.app.close_pane(self.id)
        self.app.push_screen(ConfirmScreen(f"Drop {self.kind.lower()} {self.obj_name}?",
                                           "It is deleted from the database. This can't be undone.",
                                           "Drop", danger=True), go)

    @on(Button.Pressed, "#o-data")
    def show_data(self) -> None:
        if self.obj_name:
            self.app.open_table(self.database, self.obj_name)

    @on(Button.Pressed, "#o-use")
    def use_it(self) -> None:
        if not self.obj_name:
            self.status("Apply it first.", ok=False)
            return
        params = db.routine_params(self.database, self.obj_name) if self.kind != "VIEW" else []
        args = ", ".join(f"NULL /* {p} */" for p in params)
        sql = {"PROCEDURE": f"CALL {q(self.obj_name)}({args});",
               "FUNCTION": f"SELECT {q(self.obj_name)}({args});",
               "VIEW": f"SELECT * FROM {q(self.obj_name)};"}[self.kind]
        self.app.insert_into_editor(sql)
