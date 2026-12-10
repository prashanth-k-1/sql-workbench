"""Search Table Data (Workbench: right-click a schema ▸ Search Table Data…).

Looks for a value inside the ROWS of every table — e.g. which tables mention "Ravi" — by running
SELECT … WHERE col LIKE … on each text column. Results list the table, column and row key; opening a
hit puts a SELECT for that row in the editor and runs it."""

from __future__ import annotations

import re
import time

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Input, Label, Select, Static, TabPane

import db
import design
from db import q

SYSTEM = ("information_schema", "performance_schema", "mysql", "sys")
TEXT_TYPES = ("char", "varchar", "tinytext", "text", "mediumtext", "longtext", "enum", "set", "json")
NUM_TYPES = ("tinyint", "smallint", "mediumint", "int", "bigint", "decimal", "float", "double", "year")
MODES = [("contains", "contains"), ("is exactly", "exact"), ("starts with", "starts"), ("matches REGEXP", "regexp")]


def condition(col: str, mode: str, text: str) -> tuple[str, list]:
    if mode == "regexp":
        return f"{q(col)} REGEXP %s", [text]
    if mode == "exact":
        return f"{q(col)} = %s", [text]
    esc = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{q(col)} LIKE %s", [("%" + esc + "%") if mode == "contains" else (esc + "%")]


def matches(value, mode: str, text: str) -> bool:
    if value is None:
        return False
    v = value.decode("utf8", "replace") if isinstance(value, (bytes, bytearray)) else str(value)
    if mode == "regexp":
        try:
            return re.search(text, v, re.I) is not None
        except re.error:
            return True
    if mode == "exact":
        return v.lower() == text.lower()
    if mode == "starts":
        return v.lower().startswith(text.lower())
    return text.lower() in v.lower()


def plan(databases: list[str], text: str, only_table: str | None = None) -> list[tuple[str, str, list[str], list[str]]]:
    """[(db, table, key columns, columns to search)] — text columns, plus number columns for a number."""
    numeric = re.fullmatch(r"-?\d+(\.\d+)?", text.strip()) is not None
    marks = ",".join(["%s"] * len(databases))
    _, rows = db.query(
        "SELECT c.TABLE_SCHEMA, c.TABLE_NAME, c.COLUMN_NAME, c.DATA_TYPE FROM information_schema.COLUMNS c "
        "JOIN information_schema.TABLES t ON t.TABLE_SCHEMA=c.TABLE_SCHEMA AND t.TABLE_NAME=c.TABLE_NAME "
        f"WHERE t.TABLE_TYPE='BASE TABLE' AND c.TABLE_SCHEMA IN ({marks}) "
        "ORDER BY c.TABLE_SCHEMA, c.TABLE_NAME, c.ORDINAL_POSITION", databases)
    tables: dict[tuple[str, str], list[str]] = {}
    for d, t, c, ty in rows:
        if only_table and t != only_table:
            continue
        cols = tables.setdefault((d, t), [])
        if ty in TEXT_TYPES or (numeric and ty in NUM_TYPES):
            cols.append(c)
    out = []
    for (d, t), cols in tables.items():
        if cols:
            out.append((d, t, db.primary_key(d, t), cols))
    return out


class DataSearchPane(TabPane):
    def __init__(self, database: str, table: str | None = None) -> None:
        super().__init__("🔎 Search data", id="datasearch-pane")
        self.database, self.table = database, table
        self.stop = False
        self.hits: list[tuple] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog-like"):
            with Horizontal(classes="toolbar", id="ds-bar"):
                yield Input(placeholder="value to find, e.g. Ravi", id="ds-text")
                yield Select(MODES, value="contains", allow_blank=False, compact=True, id="ds-mode")
                yield Select([("this database", "one"), ("every database", "all")], value="one",
                             allow_blank=False, compact=True, id="ds-scope")
                yield Label(" rows per table ")
                yield Input("10", id="ds-limit", restrict=r"\d*", max_length=4)
                yield Button("🔎 Search", id="ds-go", compact=True)
                yield Button("■ Stop", id="ds-stop", compact=True, disabled=True)
            yield Static(self.scope_text(), id="ds-note", classes="r-note")
            yield DataTable(id="ds-grid", zebra_stripes=True, cursor_type="row")
            yield Static("", id="ds-status", classes="status")

    def scope_text(self) -> Text:
        where = f"table {self.database}.{self.table}" if self.table else f"database {self.database}"
        return Text.assemble(("Searches inside the rows of ", design.MUTED), (where, "bold"),
                             (" (text columns; number columns too when you type a number). "
                              "Enter on a hit opens that row.", design.MUTED))

    def on_mount(self) -> None:
        g = self.query_one("#ds-grid", DataTable)
        g.add_columns("database", "table", "column", "row key", "value")
        self.query_one("#ds-text", Input).focus()

    def status(self, text: str, style: str = "") -> None:
        self.query_one("#ds-status", Static).update(Text(text, style=style))

    @on(Input.Submitted, "#ds-text")
    @on(Button.Pressed, "#ds-go")
    def go(self) -> None:
        text = self.query_one("#ds-text", Input).value
        if not text.strip():
            self.status("Type something to look for.", design.YELLOW)
            return
        mode = self.query_one("#ds-mode", Select).value
        if mode == "regexp":
            try:
                re.compile(text)
            except re.error as e:
                self.status(f"That pattern isn't valid: {e}", design.RED)
                return
        limit = int(self.query_one("#ds-limit", Input).value or 10)
        scope = self.query_one("#ds-scope", Select).value
        dbs = [d for d in db.databases() if d not in SYSTEM] if scope == "all" and not self.table else [self.database]
        g = self.query_one("#ds-grid", DataTable)
        g.clear()
        self.hits = []
        self.stop = False
        self.query_one("#ds-go", Button).disabled = True
        self.query_one("#ds-stop", Button).disabled = False
        self.search(dbs, text, mode, max(1, limit))

    @on(Button.Pressed, "#ds-stop")
    def stop_search(self) -> None:
        self.stop = True

    @work(thread=True, exclusive=True, group="datasearch")
    def search(self, dbs: list[str], text: str, mode: str, limit: int) -> None:
        t0 = time.time()
        try:
            todo = plan(dbs, text, self.table)
        except Exception as e:
            self.app.call_from_thread(self.finish, 0, 0, time.time() - t0, str(e))
            return
        found = searched = 0
        for i, (d, t, keys, cols) in enumerate(todo):
            if self.stop:
                break
            self.app.call_from_thread(self.status, f"⏳ {i + 1}/{len(todo)}  {d}.{t} …", design.YELLOW)
            conds, args = [], []
            for c in cols:
                sql, a = condition(c, mode, text)
                conds.append(sql)
                args += a
            pick = list(dict.fromkeys(keys + cols))
            sql = (f"SELECT {', '.join(q(c) for c in pick)} FROM {q(d)}.{q(t)} WHERE "
                   + " OR ".join(conds) + f" LIMIT {limit}")
            try:
                _, rows = db.query(sql, args)
            except Exception as e:     # e.g. a REGEXP MySQL dislikes — skip that table, keep going
                self.app.call_from_thread(self.status, f"{d}.{t}: {e}", design.RED)
                continue
            searched += 1
            for r in rows:
                rec = dict(zip(pick, r))
                key = {k: rec[k] for k in keys}
                for c in cols:
                    if matches(rec[c], mode, text):
                        found += 1
                        self.app.call_from_thread(self.add_hit, d, t, c, key, rec[c])
        self.app.call_from_thread(self.finish, found, searched, time.time() - t0, None)

    def add_hit(self, d, t, c, key: dict, value) -> None:
        self.hits.append((d, t, c, key))
        v = value.decode("utf8", "replace") if isinstance(value, (bytes, bytearray)) else str(value)
        keytext = ", ".join(f"{k}={key[k]}" for k in key) if key else "(no primary key)"
        self.query_one("#ds-grid", DataTable).add_row(d, t, c, keytext, v[:120])

    def finish(self, found: int, searched: int, took: float, err: str | None) -> None:
        self.query_one("#ds-go", Button).disabled = False
        self.query_one("#ds-stop", Button).disabled = True
        if err:
            self.status(err, design.RED)
        else:
            self.status(f"{'Stopped — ' if self.stop else ''}{found} match(es) in {searched} table(s) · {took:.2f}s",
                        design.GREEN if found else design.MUTED)

    @on(DataTable.RowSelected, "#ds-grid")
    def open_hit(self, event: DataTable.RowSelected) -> None:
        if event.cursor_row >= len(self.hits):
            return
        d, t, c, key = self.hits[event.cursor_row]
        if key:
            where = " AND ".join(f"{q(k)} = {db.lit(v)}" for k, v in key.items())
        else:
            where = f"{q(c)} = {db.lit(self.query_one('#ds-grid', DataTable).get_row_at(event.cursor_row)[4])}"
        sql = f"SELECT * FROM {q(d)}.{q(t)} WHERE {where};"
        self.app.query_one("#work").active = "editor-tab"
        self.app.start_run(sql, f"Search hit: {t}", None)
