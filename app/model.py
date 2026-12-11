"""Offline models (Workbench's EER model / .mwb): design tables on a diagram without a database.

A model is a .sqlmodel file (JSON): tables with columns and indexes, relationships, and where each box
sits. From the model you can
  • Forward Engineer  — create a new database from it,
  • Synchronize       — change an existing database to match it (shows the ALTER script first),
  • Update from DB    — pull a database's current structure back into the model (Reverse Engineer),
  • Export            — the CREATE script (.sql) or a picture (PNG / PDF / SVG).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, ScrollableContainer, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static, TabPane, TextArea

import db
import design
from db import q

FORMAT = "sql-practice-model"
SUFFIX = ".sqlmodel"
OBJECT_KINDS = ["VIEW", "FUNCTION", "PROCEDURE", "TRIGGER", "EVENT"]
TEMPLATES = {
    "VIEW": "CREATE VIEW view_name AS\nSELECT *\nFROM table_name;",
    "PROCEDURE": "CREATE PROCEDURE proc_name(IN p_id INT)\nBEGIN\n    SELECT * FROM table_name WHERE id = p_id;\nEND",
    "FUNCTION": "CREATE FUNCTION func_name(x INT) RETURNS INT\nDETERMINISTIC\nBEGIN\n    RETURN x * 2;\nEND",
    "TRIGGER": "CREATE TRIGGER trg_name BEFORE INSERT ON table_name\nFOR EACH ROW\nBEGIN\n    SET NEW.col = NEW.col;\nEND",
    "EVENT": "CREATE EVENT ev_name ON SCHEDULE EVERY 1 DAY\nDO\n    DELETE FROM table_name WHERE 1 = 0;",
}
ON_DELETE = ["RESTRICT", "CASCADE", "SET NULL", "NO ACTION"]
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


# =====================================================================
#  the model itself (plain dicts, saved as JSON)
# =====================================================================

def new_model(name: str = "new_model") -> dict:
    return {"format": FORMAT, "version": 1, "name": name, "tables": {}, "fks": [], "objects": [], "layout": {}}


def load(path: str | Path) -> dict:
    m = json.loads(Path(path).read_text())
    if m.get("format") != FORMAT:
        raise ValueError("This file isn't a model made by sql.")
    m.setdefault("tables", {})
    m.setdefault("fks", [])
    m.setdefault("layout", {})
    m.setdefault("objects", [])
    return m


def save(m: dict, path: str | Path) -> None:
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(m, indent=2))
    os.replace(tmp, path)


def _default_text(c: dict) -> str:
    d = c["default"]
    if d is None:
        return ""
    if "DEFAULT_GENERATED" in c["extra"] and not d.upper().startswith(("CURRENT_", "NOW")):
        return f"({d})"          # expression default, e.g. (uuid())
    return str(d)


def from_database(dbname: str, keep: dict | None = None) -> dict:
    """Reverse engineer: the structure of a live database as a model (layout kept from `keep`)."""
    m = new_model(dbname)
    if keep:
        m["layout"] = dict(keep.get("layout", {}))
        m["name"] = keep.get("name", dbname)
    for t, ty in db.tables(dbname):
        if ty != "BASE TABLE":
            continue
        pk = db.primary_key(dbname, t)
        cols = []
        for c in db.columns(dbname, t):
            cols.append(dict(name=c["name"], type=c["type"], nn=not c["null"], ai="auto_increment" in c["extra"],
                             unique=False, default=_default_text(c), pk=c["name"] in pk))
        idx = []
        fk_names = {f["name"] for f in db.foreign_keys(dbname, t)}
        for ix in db.indexes(dbname, t):
            if ix["name"] == "PRIMARY" or (ix["name"] in fk_names and not ix["unique"]):
                continue
            idx.append(dict(name=ix["name"], unique=ix["unique"], columns=ix["columns"]))
        m["tables"][t] = {"columns": cols, "indexes": idx}
    _, rows = db.query(
        "SELECT CONSTRAINT_NAME, TABLE_NAME, DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS "
        "WHERE CONSTRAINT_SCHEMA=%s", (dbname,))
    rules = {(r[1], r[0]): r[2] for r in rows}
    objs = db.schema_objects()
    for kind in OBJECT_KINDS:
        for name, _ in objs.get((dbname, kind), []):
            m["objects"].append(dict(kind=kind, name=name, sql=db.object_definition(dbname, kind, name)))
    for f in db.foreign_keys(dbname):
        if f["table"] in m["tables"]:
            m["fks"].append(dict(name=f["name"], table=f["table"], column=f["column"], ref_table=f["ref_table"],
                                 ref_column=f["ref_column"], on_delete=rules.get((f["table"], f["name"]), "RESTRICT")))
    return m


def table_sql(m: dict, name: str) -> str:
    t = m["tables"][name]
    lines = ["  " + db.column_sql(c) for c in t["columns"]]
    pk = [q(c["name"]) for c in t["columns"] if c.get("pk")]
    if pk:
        lines.append(f"  PRIMARY KEY ({', '.join(pk)})")
    for ix in t.get("indexes", []):
        lines.append(f"  {'UNIQUE ' if ix['unique'] else ''}INDEX {q(ix['name'])} "
                     f"({', '.join(q(c) for c in ix['columns'])})")
    for f in m["fks"]:
        if f["table"] == name:
            lines.append(f"  CONSTRAINT {q(f['name'])} FOREIGN KEY ({q(f['column'])}) REFERENCES "
                         f"{q(f['ref_table'])} ({q(f['ref_column'])}) ON DELETE {f.get('on_delete', 'RESTRICT')}")
    return f"CREATE TABLE {q(name)} (\n" + ",\n".join(lines) + "\n);"


def script(m: dict, dbname: str | None = None) -> str:
    out = [f"-- Model: {m.get('name', '')}", "-- Generated by sql (Forward Engineer)", ""]
    if dbname:
        out += [f"CREATE DATABASE IF NOT EXISTS {q(dbname)};", f"USE {q(dbname)};", ""]
    out += ["SET FOREIGN_KEY_CHECKS = 0;", ""]
    for t in m["tables"]:
        out += [table_sql(m, t), ""]
    for o in m.get("objects", []):
        body = o["sql"].strip().rstrip(";").rstrip()
        if o["kind"] == "VIEW":
            out += [f"-- view {o['name']}", body + ";", ""]
        else:
            out += [f"-- {o['kind'].lower()} {o['name']}", "DELIMITER $$", body + " $$", "DELIMITER ;", ""]
    out.append("SET FOREIGN_KEY_CHECKS = 1;")
    return "\n".join(out) + "\n"


def canvas_tables(m: dict) -> dict[str, list[tuple[str, str, str]]]:
    fk_cols = {(f["table"], f["column"]) for f in m["fks"]}
    return {t: [("PK" if c.get("pk") else ("FK" if (t, c["name"]) in fk_cols else "  "), c["name"], c["type"])
                for c in v["columns"]] for t, v in m["tables"].items()}


def problems(m: dict) -> list[str]:
    out = []
    for t, v in m["tables"].items():
        if not v["columns"]:
            out.append(f"{t} has no columns")
        if sum(1 for c in v["columns"] if c.get("ai")) > 1:
            out.append(f"{t}: only one AUTO_INCREMENT column is allowed")
    for f in m["fks"]:
        if f["ref_table"] not in m["tables"]:
            out.append(f"{f['table']}.{f['column']} points at a missing table {f['ref_table']}")
    return out


# ---------- the column text used by the table dialog ----------
FLAG = re.compile(r"\b(NOT\s+NULL|AUTO_INCREMENT|PRIMARY\s+KEY|PK|UNIQUE)\b", re.I)
DEFAULT = re.compile(r"\bDEFAULT\s+('(?:[^']|'')*'|\([^)]*\)|\S+)", re.I)
INDEX_LINE = re.compile(r"^(UNIQUE\s+)?(?:INDEX|KEY)\s+`?(\w+)`?\s*\(([^)]*)\)\s*$", re.I)


def column_line(c: dict) -> str:
    s = f"{c['name']} {c['type']}"
    if c.get("pk"):
        s += " PRIMARY KEY"
    elif c.get("nn"):
        s += " NOT NULL"
    if c.get("ai"):
        s += " AUTO_INCREMENT"
    if c.get("unique") and not c.get("pk"):
        s += " UNIQUE"
    d = c.get("default") or ""
    if d:
        s += " DEFAULT " + (d if d.startswith(("'", "(")) or db.NUMERIC.match(d) or d.upper() in db.DEFAULT_KEYWORDS
                            else "'" + d.replace("'", "''") + "'")
    return s


def index_line(ix: dict) -> str:
    return f"{'UNIQUE ' if ix['unique'] else ''}INDEX {ix['name']} ({', '.join(ix['columns'])})"


def parse_table(text: str) -> tuple[list[dict], list[dict]]:
    """One column per line: name TYPE [PRIMARY KEY] [NOT NULL] [AUTO_INCREMENT] [UNIQUE] [DEFAULT x];
    index lines: [UNIQUE] INDEX name (col, col). Raises ValueError with the line number."""
    cols, idx = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.split("--", 1)[0].strip().rstrip(",")
        if not line:
            continue
        im = INDEX_LINE.match(line)
        if im:
            idx.append(dict(name=im.group(2), unique=bool(im.group(1)),
                            columns=[c.strip(" `") for c in im.group(3).split(",") if c.strip()]))
            continue
        parts = line.split(None, 1)
        name = parts[0].strip("`")
        if not NAME.match(name):
            raise ValueError(f"line {n}: “{parts[0]}” isn't a valid column name")
        rest = parts[1] if len(parts) > 1 else ""
        default = ""
        dm = DEFAULT.search(rest)
        if dm:
            default = dm.group(1)
            if default.startswith("'") and default.endswith("'"):
                default = default[1:-1].replace("''", "'")
            elif default.upper() == "NULL":
                default = ""
            rest = rest[:dm.start()] + rest[dm.end():]
        flags = {f.upper().replace("  ", " ") for f in FLAG.findall(rest)}
        flags = {re.sub(r"\s+", " ", f) for f in flags}
        ctype = re.sub(r"\s+", " ", FLAG.sub("", rest)).strip()
        if not ctype:
            raise ValueError(f"line {n}: give {name} a type, e.g. {name} INT or {name} VARCHAR(50)")
        pk = "PRIMARY KEY" in flags or "PK" in flags
        cols.append(dict(name=name, type=ctype, pk=pk, nn=pk or "NOT NULL" in flags, ai="AUTO_INCREMENT" in flags,
                         unique="UNIQUE" in flags, default=default))
    if not cols:
        raise ValueError("add at least one column")
    names = [c["name"].lower() for c in cols]
    dup = {x for x in names if names.count(x) > 1}
    if dup:
        raise ValueError(f"column {', '.join(sorted(dup))} appears twice")
    for ix in idx:
        missing = [c for c in ix["columns"] if c.lower() not in names]
        if missing:
            raise ValueError(f"index {ix['name']} uses unknown column {', '.join(missing)}")
    return cols, idx


# =====================================================================
#  dialogs
# =====================================================================

class TableScreen(ModalScreen[dict | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, m: dict, name: str | None) -> None:
        super().__init__()
        self.m, self.old = m, name

    def compose(self) -> ComposeResult:
        t = self.m["tables"].get(self.old or "", {"columns": [], "indexes": []})
        text = "\n".join([column_line(c) for c in t["columns"]] + [index_line(i) for i in t.get("indexes", [])])
        if not self.old:
            text = "id INT PRIMARY KEY AUTO_INCREMENT\nname VARCHAR(100) NOT NULL\n"
        with Vertical(classes="dialog wide", id="mt-dialog"):
            yield Static(f"[b]{'Edit table ' + self.old if self.old else 'New table'}[/b]  (in the model)")
            yield Label("Table name")
            yield Input(self.old or "", placeholder="e.g. customers", id="mt-name")
            yield Label("Columns — one per line:  name TYPE  [PRIMARY KEY] [NOT NULL] [AUTO_INCREMENT] [UNIQUE] "
                        "[DEFAULT x]      Indexes:  [UNIQUE] INDEX name (col, col)")
            yield TextArea(text, id="mt-cols", show_line_numbers=True)
            yield Static("", id="mt-msg", classes="msg")
            with Horizontal(classes="buttons"):
                yield Button("Save table", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#mt-name" if not self.old else "#mt-cols").focus()
        self.check()

    @on(TextArea.Changed)
    @on(Input.Changed)
    def check(self) -> dict | None:
        msg = self.query_one("#mt-msg", Static)
        name = self.query_one("#mt-name", Input).value.strip()
        try:
            if not NAME.match(name):
                raise ValueError("give the table a name (letters, digits, _)")
            if name.lower() != (self.old or "").lower() and name.lower() in {t.lower() for t in self.m["tables"]}:
                raise ValueError(f"the model already has a table {name}")
            cols, idx = parse_table(self.query_one("#mt-cols", TextArea).text)
        except ValueError as e:
            msg.update(Text("⚠ " + str(e), style=design.YELLOW))
            return None
        msg.update(Text(f"✓ {len(cols)} column(s)" + (f", {len(idx)} index(es)" if idx else ""), style=design.GREEN))
        return {"name": name, "columns": cols, "indexes": idx}

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        r = self.check()
        if r:
            self.dismiss(r)

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class RelationshipScreen(ModalScreen[dict | None]):
    """child.column ──▶ parent.column (many children → one parent)."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, m: dict) -> None:
        super().__init__()
        self.m = m

    def cols(self, t) -> list[tuple[str, str]]:
        if not t or t not in self.m["tables"]:
            return []
        return [(f"{c['name']}  {c['type']}", c["name"]) for c in self.m["tables"][t]["columns"]]

    def compose(self) -> ComposeResult:
        names = [(t, t) for t in self.m["tables"]]
        with Vertical(classes="dialog wide"):
            yield Static("[b]New relationship[/b]  — the child column stores the parent's key "
                         "(many child rows → one parent row)")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("Child table (has the link column)")
                    yield Select(names, id="mr-child", prompt="pick a table")
                    yield Label("Link column")
                    yield Select([], id="mr-ccol", prompt="pick a column")
                with Vertical():
                    yield Label("Parent table (is pointed at)")
                    yield Select(names, id="mr-parent", prompt="pick a table")
                    yield Label("Parent column (usually its primary key)")
                    yield Select([], id="mr-pcol", prompt="pick a column")
            yield Label("When a parent row is deleted")
            yield Select([(x, x) for x in ON_DELETE], value="RESTRICT", allow_blank=False, id="mr-del")
            yield Static("", id="mr-msg", classes="msg")
            with Horizontal(classes="buttons"):
                yield Button("Add relationship", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    @on(Select.Changed, "#mr-child")
    def child_changed(self, e: Select.Changed) -> None:
        self.query_one("#mr-ccol", Select).set_options(self.cols(e.value))

    @on(Select.Changed, "#mr-parent")
    def parent_changed(self, e: Select.Changed) -> None:
        s = self.query_one("#mr-pcol", Select)
        s.set_options(self.cols(e.value))
        pk = [c["name"] for c in self.m["tables"].get(e.value, {}).get("columns", []) if c.get("pk")]
        if len(pk) == 1:
            s.value = pk[0]

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        v = {k: self.query_one(f"#mr-{k}", Select).value for k in ("child", "ccol", "parent", "pcol", "del")}
        if any(x is Select.BLANK or x is None for x in v.values()):
            self.query_one("#mr-msg", Static).update(Text("⚠ pick both tables and both columns", style=design.YELLOW))
            return
        if v["del"] == "SET NULL":
            c = next(c for c in self.m["tables"][v["child"]]["columns"] if c["name"] == v["ccol"])
            if c.get("nn"):
                self.query_one("#mr-msg", Static).update(Text(
                    f"⚠ SET NULL needs {v['ccol']} to allow NULL — it is NOT NULL", style=design.YELLOW))
                return
        name = f"fk_{v['child']}_{v['ccol']}"[:60]
        taken = {f["name"] for f in self.m["fks"]}
        k = 2
        while name in taken:
            name, k = f"fk_{v['child']}_{v['ccol']}_{k}"[:64], k + 1
        self.dismiss(dict(name=name, table=v["child"], column=v["ccol"], ref_table=v["parent"],
                          ref_column=v["pcol"], on_delete=v["del"]))

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class ObjectScreen(ModalScreen[dict | None]):
    """Edit a view / routine / trigger / event of the model as SQL. Returns {kind,name,sql} or {"remove": True}."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, obj: dict) -> None:
        super().__init__()
        self.obj = obj

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide", id="ms-dialog"):
            yield Static(f"[b]{self.obj['kind'].title()} {self.obj.get('name') or '(new)'}[/b]  (in the model)")
            yield Label("Write it as you would in the editor (no DELIMITER needed):")
            ta = TextArea.code_editor(self.obj["sql"], language="sql", id="ms-sql")
            ta.theme = "vscode_dark"
            yield ta
            yield Static("", id="mo-msg", classes="msg")
            with Horizontal(classes="buttons"):
                yield Button("Save", variant="primary", id="ok")
                if self.obj.get("name"):
                    yield Button("Remove from model", variant="error", id="remove")
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        sql = self.query_one("#ms-sql", TextArea).text.strip()
        m = db._NAME_RE.match(sql)
        kind = re.search(r"\b(VIEW|PROCEDURE|FUNCTION|TRIGGER|EVENT)\b", sql[:m.end()], re.I) if m else None
        if not m or not kind:
            self.query_one("#mo-msg", Static).update(Text(
                "⚠ It should start with CREATE VIEW / PROCEDURE / FUNCTION / TRIGGER / EVENT name …",
                style=design.YELLOW))
            return
        self.dismiss(dict(kind=kind.group(1).upper(), name=m.group(1), sql=sql))

    @on(Button.Pressed, "#remove")
    def remove(self) -> None:
        self.dismiss({"remove": True})

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class ScriptScreen(ModalScreen[bool]):
    """Show the SQL that will run (Workbench's 'Review the SQL script' step)."""
    BINDINGS = [Binding("escape", "dismiss(False)", "Cancel")]

    def __init__(self, title: str, note: str, sql: str, button: str) -> None:
        super().__init__()
        self.t, self.note, self.sql, self.b = title, note, sql, button

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide", id="ms-dialog"):
            yield Static(f"[b]{self.t}[/b]")
            yield Static(Text(self.note), classes="msg")
            ta = TextArea.code_editor(self.sql, language="sql", read_only=True, id="ms-sql")
            ta.theme = "vscode_dark"
            yield ta
            with Horizontal(classes="buttons"):
                yield Button(self.b, variant="primary", id="ok")
                yield Button("✎ Put in editor instead", id="editor")
                yield Button("Cancel", id="cancel")

    @on(Button.Pressed, "#ok")
    def ok(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#editor")
    def to_editor(self) -> None:
        self.app.insert_into_editor(self.sql)
        self.dismiss(False)

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(False)


# =====================================================================
#  the model tab
# =====================================================================

_UNSAVED = iter(range(1, 10**9))


def pane_key(path: str | None, name: str) -> str:
    return "model-" + hashlib.md5((path or f"unsaved:{name}:{next(_UNSAVED)}").encode()).hexdigest()[:10]


def run_script(sql: str, database: str | None = None) -> tuple[int, str | None]:
    """Run each statement on one connection; stops at the first error. (count done, error)."""
    from editor_tools import split_sql
    done = 0
    try:
        with db.conn(database) as c:
            with c.cursor() as cur:
                for _, _, stmt in split_sql(sql):
                    if any(l.strip() and not l.strip().startswith("--") for l in stmt.splitlines()):
                        cur.execute(stmt)
                        done += 1
            c.commit()
        return done, None
    except Exception as e:
        return done, db_err(e)


def db_err(e: Exception) -> str:
    a = getattr(e, "args", ())
    return f"{a[1]} (error {a[0]})" if len(a) >= 2 and isinstance(a[0], int) else str(e)


from er_canvas import ERCanvas  # noqa: E402


class ModelCanvas(ERCanvas):
    """The diagram canvas, but box positions live in the model file instead of the app's layout store."""

    def __init__(self, pane: "ModelPane", **kw) -> None:
        super().__init__("model", **kw)
        self.pane = pane

    def stored_layout(self) -> dict:
        return dict(self.pane.model.get("layout", {}))

    def save(self) -> None:
        new = {n: [b.x, b.y] for n, b in self.boxes.items()}
        if new != self.pane.model.get("layout"):
            self.pane.model["layout"] = new
            self.pane.mark_dirty()


class ModelPane(TabPane):
    def __init__(self, m: dict, path: str | None = None) -> None:
        self.model, self.path, self.dirty = m, path, path is None
        super().__init__(self.title_text(), id=pane_key(path, m.get("name", "")))

    def title_text(self) -> str:
        name = Path(self.path).stem if self.path else self.model.get("name", "model")
        return f"📐 {name}{' ●' if self.dirty else ''}"

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar", id="mdl-bar"):
            yield Button("💾 Save", id="mdl-save", compact=True)
            yield Button("Save as…", id="mdl-saveas", compact=True)
            yield Static("│", classes="vsep")
            yield Button("＋ Table", id="mdl-add", compact=True)
            yield Button("✎ Edit", id="mdl-edit", compact=True, tooltip="Edit the selected table (or pick one)")
            yield Button("✕ Table", id="mdl-del", compact=True)
            yield Button("＋ Link", id="mdl-rel", compact=True, tooltip="Add a relationship (foreign key)")
            yield Button("✕ Link", id="mdl-unrel", compact=True)
            yield Button("⚙ Objects", id="mdl-objects", compact=True, tooltip="Views, procedures, functions, "
                                                                              "triggers, events")
            yield Static("│", classes="vsep")
            yield Button("⇨ Create database", id="mdl-forward", compact=True, tooltip="Forward engineer: create a database from this model")
            yield Button("⇄ Sync", id="mdl-sync", compact=True,
                         tooltip="Synchronize: change a database to match this model, or update the model from a database")
            yield Button("🖼 Picture", id="mdl-picture", compact=True, tooltip="Open the diagram sharp in Preview")
            yield Button("⤓ Export…", id="mdl-export", compact=True)
            yield Button("⊞ Layout", id="mdl-auto", compact=True, tooltip="Arrange the boxes neatly")
            yield Button("⋯ More", id="mdl-more", compact=True)
        yield Static("", id="mdl-note", classes="r-note")
        with ScrollableContainer(id="mdl-scroll"):
            yield ModelCanvas(self, id="mdl-canvas")

    def on_mount(self) -> None:
        self.draw()

    # ----- state -----
    @property
    def canvas(self) -> ModelCanvas:
        return self.query_one("#mdl-canvas", ModelCanvas)

    def mark_dirty(self) -> None:
        self.dirty = True
        self.update_title()

    def update_title(self) -> None:
        try:
            tabs = self.app.query_one("#work").get_tab(self.id)
            tabs.label = self.title_text()
        except Exception:
            pass
        n, r = len(self.model["tables"]), len(self.model["fks"])
        o = len(self.model.get("objects", []))
        where = self.path or "not saved yet"
        self.query_one("#mdl-note", Static).update(Text.assemble(
            (f" {n} table{'s' if n != 1 else ''}, {r} link{'s' if r != 1 else ''}" + (f", {o} object(s)" if o else ""),
             design.MUTED),
            ("  · not saved yet" if not self.path else "", design.YELLOW),
            ("  ● unsaved changes" if self.dirty and self.path else "", design.ORANGE),
            ("   drag boxes to arrange, Enter edits", design.MUTED)))

    def draw(self, relayout: bool = False) -> None:
        self.canvas.set_model(canvas_tables(self.model), self.model["fks"],
                              max(60, (self.size.width or 120) - 4), relayout=relayout)
        self.update_title()

    def changed(self) -> None:
        self.mark_dirty()
        self.draw()

    @on(Button.Pressed, "#mdl-more")
    def more_menu(self) -> None:
        from editor_tools import PickScreen
        items = [("§t", "Tables & links"),
                 ("mdl-edit", "✎ Edit the selected table   Enter"), ("mdl-del", "✕ Delete a table…"),
                 ("mdl-unrel", "✕ Delete a link…"), ("mdl-objects", "⚙ Views, procedures, triggers…"),
                 ("§d", "Database"),
                 ("mdl-sync", "⇄ Synchronize with a database…"),
                 ("§f", "File"),
                 ("mdl-saveas", "💾 Save as…"), ("mdl-picture", "🖼 Open the diagram as a picture"),
                 ("mdl-export", "⤓ Export…")]
        self.app.push_screen(PickScreen(f"Model {self.model.get('name', '')}", items),
                             lambda k: k and self._press(k))

    def _press(self, bid: str) -> None:
        """Run a toolbar button's action even though the button itself is tucked away (hidden)."""
        b = self.query_one(f"#{bid}", Button)
        b.post_message(Button.Pressed(b))

    # ----- file -----
    @on(Button.Pressed, "#mdl-save")
    def _b_save(self) -> None:
        self.save_file()

    @on(Button.Pressed, "#mdl-saveas")
    def _b_saveas(self) -> None:
        self.save_as()

    def save_file(self, then=None) -> None:
        if not self.path:
            self.save_as(then)
            return
        self.model["layout"] = {n: [b.x, b.y] for n, b in self.canvas.boxes.items()}
        try:
            save(self.model, self.path)
        except OSError as e:
            self.app.notify(f"Couldn't save: {e}", severity="error")
            return
        self.dirty = False
        self.update_title()
        self.app.notify(f"Saved {Path(self.path).name}")
        if then:
            then()

    def save_as(self, then=None) -> None:
        def chosen(path: str) -> None:
            if not path.endswith(SUFFIX):
                path += SUFFIX
            self.path = path
            if self.model.get("name") in ("", "new_model"):
                self.model["name"] = Path(path).stem
            self.save_file(then)
            self.app.refresh_files() if hasattr(self.app, "refresh_files") else None
        default = Path(getattr(self, "suggest", "")).name or f"{self.model.get('name') or 'model'}{SUFFIX}"
        self.app.finder("save", chosen, "Save the model as", default)

    # ----- editing -----
    @on(Button.Pressed, "#mdl-add")
    def add_table(self) -> None:
        def done(r):
            if r:
                self.model["tables"][r["name"]] = {"columns": r["columns"], "indexes": r["indexes"]}
                self.canvas.selected = r["name"]
                self.changed()
        self.app.push_screen(TableScreen(self.model, None), done)

    def pick_table(self, title: str, then) -> None:
        if self.canvas.selected in self.model["tables"]:
            then(self.canvas.selected)
            return
        if not self.model["tables"]:
            self.app.notify("The model has no tables yet — add one with ＋ Table", severity="warning")
            return
        from editor_tools import PickScreen
        self.app.push_screen(PickScreen(title, [(t, t) for t in self.model["tables"]]),
                             lambda t: t and then(t))

    @on(Button.Pressed, "#mdl-edit")
    def edit_table(self) -> None:
        self.pick_table("Edit which table?", self.edit_named)

    def edit_named(self, old: str) -> None:
        def done(r):
            if not r:
                return
            new = r["name"]
            tables = {}
            for k, v in self.model["tables"].items():       # keep the order, rename in place
                tables[new if k == old else k] = {"columns": r["columns"], "indexes": r["indexes"]} if k == old else v
            self.model["tables"] = tables
            names = {c["name"] for c in r["columns"]}
            kept = []
            for f in self.model["fks"]:
                if f["table"] == old:
                    f["table"] = new
                if f["ref_table"] == old:
                    f["ref_table"] = new
                ok = (f["column"] in names if f["table"] == new else True) and \
                     (f["ref_column"] in names if f["ref_table"] == new else True)
                if ok:
                    kept.append(f)
                else:
                    self.app.notify(f"Removed link {f['name']}: its column is gone", severity="warning")
            self.model["fks"] = kept
            if old in self.model["layout"]:
                self.model["layout"][new] = self.model["layout"].pop(old)
            self.canvas.selected = new
            self.changed()
        self.app.push_screen(TableScreen(self.model, old), done)

    @on(Button.Pressed, "#mdl-del")
    def del_table(self) -> None:
        def go(t: str) -> None:
            from workbench import ConfirmScreen
            links = [f for f in self.model["fks"] if t in (f["table"], f["ref_table"])]

            def yes(ok):
                if ok:
                    del self.model["tables"][t]
                    self.model["fks"] = [f for f in self.model["fks"] if f not in links]
                    self.model["layout"].pop(t, None)
                    self.canvas.selected = None
                    self.changed()
            self.app.push_screen(ConfirmScreen(f"Remove table {t} from the model?",
                                               f"Only the model changes (no database is touched)."
                                               + (f" Its {len(links)} link(s) go too." if links else ""),
                                               "Remove", danger=True), yes)
        self.pick_table("Remove which table?", go)

    @on(Button.Pressed, "#mdl-rel")
    def add_rel(self) -> None:
        if len(self.model["tables"]) < 1:
            self.app.notify("Add tables first", severity="warning")
            return

        def done(f):
            if f:
                self.model["fks"].append(f)
                self.changed()
        self.app.push_screen(RelationshipScreen(self.model), done)

    @on(Button.Pressed, "#mdl-unrel")
    def del_rel(self) -> None:
        if not self.model["fks"]:
            self.app.notify("The model has no links", severity="warning")
            return
        from editor_tools import PickScreen

        def picked(k):
            if k is not None:
                self.model["fks"].pop(int(k))
                self.changed()
        self.app.push_screen(PickScreen("Remove which link?", [
            (str(i), f"{f['table']}.{f['column']} → {f['ref_table']}.{f['ref_column']}")
            for i, f in enumerate(self.model["fks"])]), picked)

    @on(Button.Pressed, "#mdl-objects")
    def objects(self) -> None:
        from editor_tools import PickScreen
        objs = self.model.setdefault("objects", [])
        items = [(str(i), f"{o['kind'].lower():<9} {o['name']}") for i, o in enumerate(objs)]
        items += [(f"new:{k}", f"＋ New {k.lower()}") for k in OBJECT_KINDS]

        def picked(k):
            if k is None:
                return
            if k.startswith("new:"):
                i, obj = None, dict(kind=k[4:], name="", sql=TEMPLATES[k[4:]])
            else:
                i, obj = int(k), objs[int(k)]

            def done(r):
                if not r:
                    return
                if r.get("remove"):
                    objs.pop(i)
                elif i is None:
                    objs.append(r)
                else:
                    objs[i] = r
                self.mark_dirty()
            self.app.push_screen(ObjectScreen(obj), done)
        self.app.push_screen(PickScreen("Views, routines, triggers and events in the model", items), picked)

    @on(Button.Pressed, "#mdl-auto")
    def auto(self) -> None:
        self.draw(relayout=True)

    def on_key(self, event) -> None:
        if event.key == "enter" and self.canvas.has_focus and self.canvas.selected:
            event.stop()
            self.edit_named(self.canvas.selected)

    # ----- export -----
    @on(Button.Pressed, "#mdl-picture")
    def picture(self) -> None:
        import er_export
        stem = (Path(self.path).stem if self.path else self.model.get("name")) or "model"
        er_export.show_picture(self.app, self.canvas.boxes, self.canvas.fks, f"Model: {self.model.get('name', '')}",
                               stem)

    @on(Button.Pressed, "#mdl-export")
    def export(self) -> None:
        import er_export
        from editor_tools import PickScreen
        items = [("sql", "SQL script (.sql) — CREATE statements for every table")] + er_export.formats()

        def picked(fmt):
            if not fmt:
                return
            stem = (Path(self.path).stem if self.path else self.model.get("name")) or "model"

            def save_to(path: str) -> None:
                try:
                    if fmt == "sql":
                        path = path if path.endswith(".sql") else path + ".sql"
                        Path(path).write_text(script(self.model))
                    else:
                        path = er_export.save(path, fmt, self.canvas.boxes, self.canvas.fks,
                                              f"Model: {self.model.get('name', '')}")
                except Exception as e:
                    self.app.notify(f"Couldn't export: {e}", severity="error")
                    return
                self.app.notify(f"Saved {Path(path).name}")
            self.app.finder("save", save_to, "Export the model", f"{stem}.{fmt}")
        self.app.push_screen(PickScreen("Export the model as", items), picked)

    # ----- to / from a database -----
    def check_model(self) -> bool:
        if not self.model["tables"]:
            self.app.notify("The model is empty — add tables first", severity="warning")
            return False
        p = problems(self.model)
        if p:
            self.app.notify("Fix the model first:\n" + "\n".join(p[:5]), severity="error", timeout=10)
            return False
        return True

    @on(Button.Pressed, "#mdl-forward")
    def forward(self) -> None:
        if hasattr(self.app, "need_mysql") and not self.app.need_mysql("Forward engineer"):
            return
        if not self.check_model():
            return
        from workbench import FormScreen
        suggested = re.sub(r"\W", "_", (Path(self.path).stem if self.path else self.model.get("name")) or "model")

        def named(v):
            if not v:
                return
            name = v["db"].strip()
            if not NAME.match(name):
                self.app.notify("That isn't a valid database name", severity="error")
                return
            if name in db.databases() and db.tables(name):
                self.app.notify(f"{name} already has tables. Use ⇄ Synchronize to change an existing database.",
                                severity="warning", timeout=10)
                return
            sql = script(self.model, name)

            def go(ok):
                if ok:
                    self.run_and_report(sql, None, f"Created {name} from the model", name)
            self.app.push_screen(ScriptScreen(f"Forward engineer → {name}",
                                              f"This creates database {name} with {len(self.model['tables'])} "
                                              "table(s). Review the script:", sql, "▶ Run it"), go)
        self.app.push_screen(FormScreen("Forward engineer", [("db", "New database name", "e.g. shop", suggested)],
                                        "Makes a new database from this model.", "Next ›"), named)

    @work(thread=True, group="model-run")
    def run_and_report(self, sql: str, database: str | None, ok_text: str, select_db: str | None) -> None:
        done, err = run_script(sql, database)

        def report():
            if err:
                self.app.notify(f"Stopped after {done} statement(s): {err}", severity="error", timeout=15)
            else:
                self.app.notify(f"✓ {ok_text} ({done} statements)")
            try:
                self.app.refresh_db_tree()
            except Exception:
                pass
        self.app.call_from_thread(report)

    @on(Button.Pressed, "#mdl-sync")
    def sync(self) -> None:
        from editor_tools import PickScreen
        if hasattr(self.app, "need_mysql") and not self.app.need_mysql("Synchronize"):
            return

        def direction(k):
            if not k:
                return
            try:
                dbs = [d for d in db.databases() if d not in ("information_schema", "performance_schema", "mysql",
                                                                 "sys")]
            except Exception as e:
                self.app.notify(db_err(e), severity="error")
                return
            if not dbs:
                self.app.notify("There are no databases yet — use ⇨ Forward engineer", severity="warning")
                return
            if k == "to_db":
                if self.check_model():
                    self.app.push_screen(PickScreen("Change which database to match the model?",
                                                    [(d, d) for d in dbs]), lambda d: d and self.sync_to(d))
            else:
                self.app.push_screen(PickScreen("Read the structure of which database into the model?",
                                                [(d, d) for d in dbs]), lambda d: d and self.sync_from(d))
        self.app.push_screen(PickScreen("Synchronize", [
            ("to_db", "Model ⇨ database: change a database so it matches this model (shows the script first)"),
            ("from_db", "Database ⇨ model: replace the model's tables with a database's current structure")]),
            direction)

    def sync_from(self, d: str) -> None:
        try:
            self.model = from_database(d, keep=self.model)
        except Exception as e:
            self.app.notify(db_err(e), severity="error")
            return
        self.changed()
        self.app.notify(f"The model now matches {d} — 💾 Save to keep it")

    @work(thread=True, exclusive=True, group="model-sync")
    def sync_to(self, target: str) -> None:
        """Build the model in a scratch database, compare it with the target, drop the scratch database."""
        import compare
        tmp = f"zz_sqlpractice_model_{os.getpid()}"
        try:
            done, err = run_script(script(self.model, tmp))
            if err:
                raise RuntimeError("The model itself has a problem: " + err)
            diffs, sql = compare.compare(tmp, target)
        except Exception as e:
            self.app.call_from_thread(self.app.notify, db_err(e) if not isinstance(e, RuntimeError) else str(e),
                                      severity="error", timeout=12)
            return
        finally:
            try:
                db.execute(f"DROP DATABASE IF EXISTS {q(tmp)}")
            except Exception:
                pass
        sql = sql.replace(f"`{tmp}`", "the model").replace(tmp, "the model")
        diffs = [(o, d.replace(tmp, "the model"), k) for o, d, k in diffs]
        self.app.call_from_thread(self.show_sync, target, diffs, sql)

    def show_sync(self, target: str, diffs, sql: str) -> None:
        if not diffs:
            self.app.notify(f"✓ {target} already matches the model — nothing to change")
            return
        note = f"{len(diffs)} difference(s) between the model and {target}:\n" + "\n".join(
            f"  {'＋' if k == 'add' else '－' if k == 'drop' else '≠'} {o}: {d}" for o, d, k in diffs[:12])
        if len(diffs) > 12:
            note += f"\n  … and {len(diffs) - 12} more"
        if any(k == "drop" for _, _, k in diffs):
            note += "\n⚠ Some changes DROP tables or columns in the database — their data is lost."

        def go(ok):
            if ok:
                self.run_and_report(sql, target, f"{target} now matches the model", None)
        self.app.push_screen(ScriptScreen(f"Synchronize model ⇨ {target}", note, sql, "▶ Apply to " + target), go)


def open_model_file(app, path: str) -> None:
    if str(path).lower().endswith(".mwb"):
        import mwb
        try:
            m = mwb.parse(path)
        except Exception as e:
            app.notify(f"Can't open {Path(path).name}: {e}", severity="error", timeout=10)
            return
        pane = ModelPane(m, None)
        pane.suggest = str(Path(path).with_suffix(SUFFIX))
        show(app, pane)
        app.notify(f"Opened the Workbench model {Path(path).name}: {len(m['tables'])} table(s), "
                   f"{len(m['fks'])} link(s). 💾 Save keeps it as a .sqlmodel.", timeout=8)
        return
    for p in app.query(ModelPane):
        if p.path and Path(p.path).resolve() == Path(path).resolve():
            app.query_one("#work").active = p.id
            return
    try:
        m = load(path)
    except Exception as e:
        app.notify(f"Can't open {Path(path).name}: {e}", severity="error")
        return
    show(app, ModelPane(m, str(path)))


def show(app, pane: ModelPane) -> None:
    work_ = app.query_one("#work")
    if work_.query(f"#{pane.id}"):
        work_.active = pane.id
    else:
        app.run_worker(app._open_pane(pane))


def start_menu(app) -> None:
    from editor_tools import PickScreen

    def picked(k):
        if k == "new":
            show(app, ModelPane(new_model()))
        elif k == "open":
            app.finder("file", lambda p: open_model_file(app, p), "Open a model (.sqlmodel or Workbench .mwb)")
        elif k == "reverse":
            dbs = [d for d in db.databases() if d not in ("information_schema", "performance_schema", "mysql", "sys")]
            app.push_screen(PickScreen("Reverse engineer which database?", [(d, d) for d in dbs]),
                            lambda d: d and reverse(app, d))
    app.push_screen(PickScreen("Models (design tables without a database)", [
        ("new", "＋ New empty model"),
        ("open", "📂 Open a model file (.sqlmodel, or a MySQL Workbench .mwb)…"),
        ("reverse", "⟲ Reverse engineer: make a model from an existing database")]), picked)


def reverse(app, d: str) -> None:
    try:
        m = from_database(d)
    except Exception as e:
        app.notify(db_err(e), severity="error")
        return
    show(app, ModelPane(m))
