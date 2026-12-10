"""Schema compare: show how two databases differ and write the SQL that makes the
target look like the source (Workbench's 'Compare schemas' / 'Synchronize')."""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Label, Select, Static, TabPane, TextArea

import db
from db import lit, q

TIME_FUNCS = ("CURRENT_TIMESTAMP", "NOW()", "CURRENT_DATE", "CURRENT_TIME", "LOCALTIMESTAMP")


def column_info(dbname: str) -> dict[str, dict[str, dict]]:
    _, rows = db.query(
        "SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA, ORDINAL_POSITION, "
        "COLLATION_NAME FROM information_schema.COLUMNS c JOIN information_schema.TABLES t USING "
        "(TABLE_SCHEMA, TABLE_NAME) WHERE c.TABLE_SCHEMA=%s AND t.TABLE_TYPE='BASE TABLE' "
        "ORDER BY TABLE_NAME, ORDINAL_POSITION", (dbname,))
    out: dict[str, dict[str, dict]] = {}
    for t, c, ty, nul, dflt, extra, pos, coll in rows:
        out.setdefault(t, {})[c] = dict(type=ty, null=nul == "YES", default=dflt,
                                        extra=(extra or "").replace("DEFAULT_GENERATED", "").strip(), pos=pos)
    return out


def column_def(name: str, c: dict) -> str:
    s = f"{q(name)} {c['type']}" + ("" if c["null"] else " NOT NULL")
    d = c["default"]
    if d is not None:
        s += f" DEFAULT {d}" if d.upper().startswith(TIME_FUNCS) or d.startswith("(") else f" DEFAULT {lit(d)}"
    elif c["null"]:
        s += " DEFAULT NULL"
    if c["extra"]:
        s += " " + c["extra"].upper().replace("ON UPDATE", "ON UPDATE")
    return s


def index_info(dbname: str) -> dict[str, dict[str, tuple]]:
    _, rows = db.query(
        "SELECT TABLE_NAME, INDEX_NAME, NON_UNIQUE, INDEX_TYPE, GROUP_CONCAT(COLUMN_NAME ORDER BY SEQ_IN_INDEX) "
        "FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=%s GROUP BY TABLE_NAME, INDEX_NAME, NON_UNIQUE, "
        "INDEX_TYPE", (dbname,))
    out: dict[str, dict[str, tuple]] = {}
    for t, name, nonu, typ, cols in rows:
        out.setdefault(t, {})[name] = (not nonu, typ, cols)
    return out


def fk_info(dbname: str) -> dict[str, dict[str, tuple]]:
    _, rows = db.query(
        "SELECT k.TABLE_NAME, k.CONSTRAINT_NAME, GROUP_CONCAT(k.COLUMN_NAME ORDER BY k.ORDINAL_POSITION), "
        "k.REFERENCED_TABLE_NAME, GROUP_CONCAT(k.REFERENCED_COLUMN_NAME ORDER BY k.ORDINAL_POSITION), "
        "r.DELETE_RULE, r.UPDATE_RULE FROM information_schema.KEY_COLUMN_USAGE k "
        "JOIN information_schema.REFERENTIAL_CONSTRAINTS r ON r.CONSTRAINT_SCHEMA=k.TABLE_SCHEMA "
        "AND r.CONSTRAINT_NAME=k.CONSTRAINT_NAME AND r.TABLE_NAME=k.TABLE_NAME "
        "WHERE k.TABLE_SCHEMA=%s AND k.REFERENCED_TABLE_NAME IS NOT NULL "
        "GROUP BY k.TABLE_NAME, k.CONSTRAINT_NAME, k.REFERENCED_TABLE_NAME, r.DELETE_RULE, r.UPDATE_RULE", (dbname,))
    out: dict[str, dict[str, tuple]] = {}
    for t, name, cols, rt, rcols, dele, upd in rows:
        out.setdefault(t, {})[name] = (cols, rt, rcols, dele, upd)
    return out


def index_sql(name: str, ix: tuple) -> str:
    unique, typ, cols = ix
    cl = ", ".join(q(c) for c in cols.split(","))
    if name == "PRIMARY":
        return f"ADD PRIMARY KEY ({cl})"
    word = "FULLTEXT INDEX" if typ == "FULLTEXT" else "UNIQUE INDEX" if unique else "INDEX"
    return f"ADD {word} {q(name)} ({cl})"


def fk_sql(name: str, fk: tuple) -> str:
    cols, rt, rcols, dele, upd = fk
    return (f"ADD CONSTRAINT {q(name)} FOREIGN KEY ({', '.join(q(c) for c in cols.split(','))}) "
            f"REFERENCES {q(rt)} ({', '.join(q(c) for c in rcols.split(','))}) ON DELETE {dele} ON UPDATE {upd}")


def _norm(sql: str) -> str:
    """Ignore parts that only record when an object was created."""
    import re
    return re.sub(r"\s+STARTS\s+'[^']*'", "", sql).strip().rstrip(";").rstrip()


def compare(src: str, dst: str) -> tuple[list[tuple[str, str, str]], str]:
    """Returns ([(object, difference, kind)], script that changes dst to match src)."""
    diffs: list[tuple[str, str, str]] = []
    script = [f"-- Make `{dst}` look like `{src}`. Read it before running!",
              f"USE {q(dst)};", "SET FOREIGN_KEY_CHECKS = 0;", ""]
    sc, dc = column_info(src), column_info(dst)
    si, di = index_info(src), index_info(dst)
    sf, df = fk_info(src), fk_info(dst)
    for t in sorted(set(sc) - set(dc)):
        diffs.append((t, f"table only in {src}", "add"))
        script += [f"-- new table {t}", db.create_statement(src, t), ""]
    for t in sorted(set(dc) - set(sc)):
        diffs.append((t, f"table only in {dst}", "drop"))
        script += [f"-- {t} is not in {src}. Remove the -- to delete it (its data is lost):",
                   f"-- DROP TABLE {q(t)};", ""]
    for t in sorted(set(sc) & set(dc)):
        alters, risky = [], []
        s_cols, d_cols = sc[t], dc[t]
        prev = None
        for c in sorted(s_cols, key=lambda n: s_cols[n]["pos"]):
            where = f" AFTER {q(prev)}" if prev else " FIRST"
            if c not in d_cols:
                diffs.append((f"{t}.{c}", f"column only in {src}: {s_cols[c]['type']}", "add"))
                alters.append(f"ADD COLUMN {column_def(c, s_cols[c])}{where}")
            else:
                a, b = s_cols[c], d_cols[c]
                if (a["type"], a["null"], a["default"], a["extra"]) != (b["type"], b["null"], b["default"], b["extra"]):
                    diffs.append((f"{t}.{c}", f"{b['type']}{'' if b['null'] else ' NOT NULL'} → "
                                              f"{a['type']}{'' if a['null'] else ' NOT NULL'}", "change"))
                    alters.append(f"MODIFY COLUMN {column_def(c, a)}")
            prev = c
        for c in d_cols:
            if c not in s_cols:
                diffs.append((f"{t}.{c}", f"column only in {dst}", "drop"))
                risky.append(f"DROP COLUMN {q(c)}")
        s_ix, d_ix = si.get(t, {}), di.get(t, {})
        s_fk, d_fk = sf.get(t, {}), df.get(t, {})
        fk_backing = {fk[0] for fk in d_fk.values()}
        for name in d_fk:
            if name not in s_fk or s_fk[name] != d_fk[name]:
                diffs.append((f"{t}: {name}", "foreign key differs" if name in s_fk else f"foreign key only in {dst}",
                              "change" if name in s_fk else "drop"))
                alters.insert(0, f"DROP FOREIGN KEY {q(name)}")
        for name, ix in s_ix.items():
            if name not in d_ix:
                diffs.append((f"{t}: {name}", f"index only in {src} ({ix[2]})", "add"))
                alters.append(index_sql(name, ix))
            elif d_ix[name] != ix:
                diffs.append((f"{t}: {name}", f"index differs ({d_ix[name][2]} → {ix[2]})", "change"))
                alters.append("DROP PRIMARY KEY" if name == "PRIMARY" else f"DROP INDEX {q(name)}")
                alters.append(index_sql(name, ix))
        for name, ix in d_ix.items():
            if name not in s_ix and ix[2] not in fk_backing:
                diffs.append((f"{t}: {name}", f"index only in {dst}", "drop"))
                alters.append(f"DROP INDEX {q(name)}")
        for name, fk in s_fk.items():
            if name not in d_fk or d_fk[name] != fk:
                if name not in d_fk:
                    diffs.append((f"{t}: {name}", f"foreign key only in {src} → {fk[1]}", "add"))
                alters.append(fk_sql(name, fk))
        if alters:
            script.append(f"ALTER TABLE {q(t)}\n    " + ",\n    ".join(alters) + ";")
        if risky:
            script.append(f"-- Columns not in {src}. Remove the -- to delete them (their data is lost):")
            script.append(f"-- ALTER TABLE {q(t)} " + ", ".join(risky) + ";")
        if alters or risky:
            script.append("")
    objs = db.schema_objects()
    for kind in ("VIEW", "PROCEDURE", "FUNCTION", "TRIGGER", "EVENT"):
        sn = {n for n, _ in objs.get((src, kind), [])}
        dn = {n for n, _ in objs.get((dst, kind), [])}
        for n in sorted(sn - dn):
            diffs.append((n, f"{kind.lower()} only in {src}", "add"))
            body = db.object_definition(src, kind, n)
            script += ([body] if kind == "VIEW" else ["DELIMITER //", body + " //", "DELIMITER ;"]) + [""]
        for n in sorted(dn - sn):
            diffs.append((n, f"{kind.lower()} only in {dst}", "drop"))
            script += [f"-- DROP {kind} {q(n)};", ""]
        for n in sorted(sn & dn):
            if _norm(db.object_definition(src, kind, n)) != _norm(db.object_definition(dst, kind, n)):
                diffs.append((n, f"{kind.lower()} differs", "change"))
                body = db.object_definition(src, kind, n)
                if kind == "VIEW":
                    script += [body.replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1), ""]
                else:
                    script += ["DELIMITER //", f"DROP {kind} IF EXISTS {q(n)} //", body + " //", "DELIMITER ;", ""]
    script.append("SET FOREIGN_KEY_CHECKS = 1;")
    return diffs, "\n".join(script) + "\n"


class ComparePane(TabPane):
    def __init__(self) -> None:
        super().__init__("⇄ Compare", id="compare-pane")

    def compose(self) -> ComposeResult:
        dbs = [(d, d) for d in db.databases()]
        with Horizontal(classes="toolbar"):
            yield Label(" Source (the model) ")
            yield Select(dbs, allow_blank=False, compact=True, id="cmp-src")
            yield Label("  → Target (gets changed) ")
            yield Select(dbs, allow_blank=False, compact=True, id="cmp-dst",
                         value=dbs[1][1] if len(dbs) > 1 else dbs[0][1])
            yield Button("Compare", id="cmp-go", compact=True, variant="primary")
            yield Button("✎ Put script in editor", id="cmp-use", compact=True)
        yield Static("Compares tables, columns, indexes, foreign keys, views and routines. Nothing is changed until "
                     "you run the script yourself. Deletions are written commented out (--) so data isn't lost by "
                     "accident.", classes="status")
        yield DataTable(id="cmp-grid", zebra_stripes=True, cursor_type="row", classes="smallgrid")
        yield TextArea.code_editor("", language="sql", theme="vscode_dark", read_only=True, id="cmp-sql",
                                   classes="osql")

    @on(Button.Pressed, "#cmp-go")
    def run_compare(self) -> None:
        src, dst = self.query_one("#cmp-src", Select).value, self.query_one("#cmp-dst", Select).value
        if src == dst:
            self.app.notify("Pick two different databases", severity="warning")
            return
        try:
            diffs, script = compare(src, dst)
        except Exception as e:
            self.app.notify(str(e), severity="error", timeout=10)
            return
        g = self.query_one("#cmp-grid", DataTable)
        g.clear(columns=True)
        g.add_columns("", "Object", "Difference")
        style = {"add": ("＋", "green"), "drop": ("－", "red"), "change": ("≠", "yellow")}
        for obj, what, kind in diffs:
            sym, st = style[kind]
            g.add_row(Text(sym, style=st), obj, Text(what, style=st))
        if not diffs:
            g.add_row("✓", "—", Text(f"{src} and {dst} have the same structure", style="green"))
        self.query_one("#cmp-sql", TextArea).load_text(script if diffs else "-- nothing to change\n")
        self.script = script if diffs else ""

    @on(Button.Pressed, "#cmp-use")
    def use_script(self) -> None:
        if getattr(self, "script", ""):
            self.app.insert_into_editor(self.script)
