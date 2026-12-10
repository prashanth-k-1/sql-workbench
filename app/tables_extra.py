"""Indexes & keys editor and table maintenance (Analyze / Optimize / Check / Checksum)."""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, Label, Select, SelectionList, Static

import db
from db import q

RULES = ["RESTRICT", "CASCADE", "SET NULL", "NO ACTION"]
RULE_HELP = {"RESTRICT": "refuse (default)", "CASCADE": "do the same to child rows",
             "SET NULL": "set the child column to NULL", "NO ACTION": "refuse (same as RESTRICT)"}


def index_rows(dbname: str, table: str) -> list[dict]:
    cols, rows = db.query(f"SHOW INDEX FROM {q(dbname)}.{q(table)}")
    out: dict[str, dict] = {}
    for r in rows:
        d = dict(zip(cols, r))
        name = d["Key_name"]
        kind = ("PRIMARY KEY" if name == "PRIMARY" else "FULLTEXT" if d["Index_type"] == "FULLTEXT"
                else "UNIQUE" if not d["Non_unique"] else "INDEX")
        ix = out.setdefault(name, dict(name=name, kind=kind, columns=[], type=d["Index_type"],
                                       card=d["Cardinality"], visible=d.get("Visible", "YES")))
        ix["columns"].append(d["Column_name"] + (f"({d['Sub_part']})" if d.get("Sub_part") else ""))
    return list(out.values())


def fk_rows(dbname: str, table: str) -> list[dict]:
    _, rows = db.query(
        "SELECT k.CONSTRAINT_NAME, GROUP_CONCAT(k.COLUMN_NAME ORDER BY k.ORDINAL_POSITION), k.REFERENCED_TABLE_NAME, "
        "GROUP_CONCAT(k.REFERENCED_COLUMN_NAME ORDER BY k.ORDINAL_POSITION), r.UPDATE_RULE, r.DELETE_RULE "
        "FROM information_schema.KEY_COLUMN_USAGE k JOIN information_schema.REFERENTIAL_CONSTRAINTS r "
        "ON r.CONSTRAINT_SCHEMA = k.TABLE_SCHEMA AND r.CONSTRAINT_NAME = k.CONSTRAINT_NAME AND r.TABLE_NAME = k.TABLE_NAME "
        "WHERE k.TABLE_SCHEMA=%s AND k.TABLE_NAME=%s AND k.REFERENCED_TABLE_NAME IS NOT NULL "
        "GROUP BY k.CONSTRAINT_NAME, k.REFERENCED_TABLE_NAME, r.UPDATE_RULE, r.DELETE_RULE", (dbname, table))
    return [dict(name=r[0], cols=r[1], ref_table=r[2], ref_cols=r[3], on_update=r[4], on_delete=r[5]) for r in rows]


class IndexScreen(ModalScreen[str | None]):
    """Returns the ALTER TABLE statement."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, table: str, columns: list[str]) -> None:
        super().__init__()
        self.table, self.columns = table, columns

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]New index on {self.table}[/b]")
            yield Static("An index is like a book's index: MySQL finds rows by these columns without reading the "
                         "whole table. Index the columns you search (WHERE), join (ON) or sort (ORDER BY) on.",
                         classes="msg")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Kind")
                    yield Select([("INDEX — just faster lookups", "INDEX"),
                                  ("UNIQUE — also forbids duplicate values", "UNIQUE"),
                                  ("FULLTEXT — word search in text (MATCH … AGAINST)", "FULLTEXT")],
                                 value="INDEX", allow_blank=False, id="i-kind")
                with Vertical():
                    yield Label("Name")
                    yield Input(id="i-name")
            yield Label("Columns (in order; the first one matters most)")
            yield SelectionList(*[(c, c) for c in self.columns], id="i-cols")
            yield Static("", id="i-sql", classes="msg")
            with Horizontal(classes="buttons"):
                yield Button("Create index", variant="primary", id="i-ok")
                yield Button("Cancel", id="i-cancel")

    def on_mount(self) -> None:
        self.order: list[str] = []
        self.refresh_sql()

    @on(SelectionList.SelectedChanged)
    def picked(self) -> None:
        sel = set(self.query_one(SelectionList).selected)
        self.order = [c for c in self.order if c in sel] + [c for c in self.columns if c in sel and c not in self.order]
        name = self.query_one("#i-name", Input)
        if not name.value or name.value.startswith(("idx_", "uq_", "ft_")):
            prefix = {"INDEX": "idx", "UNIQUE": "uq", "FULLTEXT": "ft"}[self.query_one("#i-kind", Select).value]
            name.value = f"{prefix}_{self.table}_" + "_".join(self.order) if self.order else ""
        self.refresh_sql()

    @on(Select.Changed, "#i-kind")
    @on(Input.Changed, "#i-name")
    def refresh_sql(self) -> None:
        self.query_one("#i-sql", Static).update(Text("SQL: " + (self.sql() or "pick at least one column"), style="dim"))

    def sql(self) -> str | None:
        order = getattr(self, "order", [])
        if not order:
            return None
        kind = self.query_one("#i-kind", Select).value
        name = self.query_one("#i-name", Input).value.strip() or f"idx_{self.table}"
        word = {"INDEX": "INDEX", "UNIQUE": "UNIQUE INDEX", "FULLTEXT": "FULLTEXT INDEX"}[kind]
        return f"ALTER TABLE {q(self.table)} ADD {word} {q(name)} ({', '.join(q(c) for c in order)});"

    @on(Button.Pressed, "#i-ok")
    def ok(self) -> None:
        if self.sql():
            self.dismiss(self.sql())

    @on(Button.Pressed, "#i-cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class ForeignKeyScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, dbname: str, table: str | None, columns: list[str]) -> None:
        super().__init__()
        self.tables = [t for t, ty in db.tables(dbname) if ty != "VIEW"]
        self.pick_child = table is None
        if table is None:
            table = self.tables[0] if self.tables else ""
            columns = [c["name"] for c in db.columns(dbname, table)] if table else []
        self.dbname, self.table, self.columns = dbname, table, columns

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]New relationship (foreign key){'' if self.pick_child else ' on ' + self.table}[/b]")
            yield Static("A foreign key says “this column holds an id from that other table”. MySQL then refuses "
                         "values that don't exist there, and decides what happens when the parent row changes.",
                         classes="msg")
            if self.pick_child:
                yield Label("Child table (the one that holds the id of the other)")
                yield Select([(t, t) for t in self.tables], value=self.table, allow_blank=False, id="f-child")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Column in child" if self.pick_child else f"Column in {self.table}")
                    yield Select([(c, c) for c in self.columns], allow_blank=False, id="f-col")
                with Vertical():
                    yield Label("Points to table")
                    yield Select([(t, t) for t in self.tables], allow_blank=False, id="f-table")
                with Vertical():
                    yield Label("…column")
                    yield Select([], id="f-refcol")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("When the parent row is DELETED")
                    yield Select([(f"{r} — {RULE_HELP[r]}", r) for r in RULES], value="RESTRICT",
                                 allow_blank=False, id="f-del")
                with Vertical():
                    yield Label("When the parent id is UPDATED")
                    yield Select([(f"{r} — {RULE_HELP[r]}", r) for r in RULES], value="CASCADE",
                                 allow_blank=False, id="f-upd")
            yield Static("", id="f-sql", classes="msg")
            with Horizontal(classes="buttons"):
                yield Button("Add foreign key", variant="primary", id="f-ok")
                yield Button("Cancel", id="f-cancel")

    def on_mount(self) -> None:
        self.table_changed()

    @on(Select.Changed, "#f-child")
    def child_changed(self, event: Select.Changed) -> None:
        self.table = event.value
        self.columns = [c["name"] for c in db.columns(self.dbname, self.table)]
        self.query_one("#f-col", Select).set_options([(c, c) for c in self.columns])
        if self.columns:
            self.query_one("#f-col", Select).value = self.columns[-1]
        self.refresh_sql()

    @on(Select.Changed, "#f-table")
    def table_changed(self) -> None:
        t = self.query_one("#f-table", Select).value
        if t is Select.BLANK:
            return
        cols = [c["name"] for c in db.columns(self.dbname, t)]
        pk = db.primary_key(self.dbname, t)
        sel = self.query_one("#f-refcol", Select)
        sel.set_options([(c, c) for c in cols])
        if cols:
            sel.value = pk[0] if pk else cols[0]
        self.refresh_sql()

    @on(Select.Changed)
    def refresh_sql(self) -> None:
        self.query_one("#f-sql", Static).update(Text("SQL: " + (self.sql() or "…"), style="dim"))

    def sql(self) -> str | None:
        v = {k: self.query_one(f"#f-{k}", Select).value for k in ("col", "table", "refcol", "del", "upd")}
        if any(x is Select.BLANK for x in v.values()):
            return None
        name = f"fk_{self.table}_{v['col']}"
        return (f"ALTER TABLE {q(self.table)} ADD CONSTRAINT {q(name)} FOREIGN KEY ({q(v['col'])}) "
                f"REFERENCES {q(v['table'])} ({q(v['refcol'])}) ON DELETE {v['del']} ON UPDATE {v['upd']};")

    @on(Button.Pressed, "#f-ok")
    def ok(self) -> None:
        if self.sql():
            self.dismiss(self.sql())

    @on(Button.Pressed, "#f-cancel")
    def cancel(self) -> None:
        self.dismiss(None)


MAINT_HELP = {
    "ANALYZE": "Re-counts how values are spread in each index, so MySQL picks better plans. Safe, quick.",
    "OPTIMIZE": "Rebuilds the table to free unused space and defragment it. Can take a while on big tables.",
    "CHECK": "Looks for damage or errors in the table and its indexes. Read-only.",
    "CHECKSUM": "A fingerprint of all the data — equal numbers mean equal data (handy to compare copies).",
    "REPAIR": "Fixes damaged MyISAM/ARCHIVE/CSV tables. InnoDB (the normal engine) repairs itself, so it says "
              "'not supported' there.",
}


def table_stats(dbname: str, table: str) -> str:
    _, r = db.query("SELECT ENGINE, TABLE_ROWS, DATA_LENGTH, INDEX_LENGTH, DATA_FREE, AUTO_INCREMENT, "
                    "CREATE_TIME, UPDATE_TIME, TABLE_COLLATION, ROW_FORMAT FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s", (dbname, table))
    if not r:
        return ""
    eng, rows, data, idx, free, ai, created, updated, coll, fmt = r[0]
    kb = lambda n: f"{(n or 0) / 1024:.1f} KB"  # noqa: E731
    return (f"[b]Engine[/b] {eng} ({fmt})   [b]≈ rows[/b] {rows}   [b]data[/b] {kb(data)}   "
            f"[b]indexes[/b] {kb(idx)}   [b]unused space[/b] {kb(free)}\n"
            f"[b]next AUTO_INCREMENT[/b] {ai or '-'}   [b]created[/b] {created}   "
            f"[b]last change[/b] {updated or '-'}   [b]collation[/b] {coll}")
