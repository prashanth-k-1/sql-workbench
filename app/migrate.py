"""Migration wizard: copy a SQLite database, a folder of CSV files, or a PostgreSQL / SQL Server database
into MySQL."""

from __future__ import annotations

import csv
import re
import sqlite3
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, RichLog, SelectionList, Static

import db
from db import q

BATCH = 500


# ---------------- reading the source ----------------

def sqlite_type(decl: str, pk: bool, indexed: bool) -> str:
    d = (decl or "").upper()
    if "INT" in d:
        return "BIGINT"
    m = re.search(r"(VAR)?CHAR\s*\((\d+)\)", d)
    if m:
        return f"VARCHAR({m.group(2)})" if int(m.group(2)) <= 16383 else "TEXT"
    if any(k in d for k in ("CHAR", "CLOB", "TEXT")) or d == "":
        return "VARCHAR(255)" if (pk or indexed) else ("TEXT" if d else "TEXT")
    if "BLOB" in d:
        return "LONGBLOB"
    if any(k in d for k in ("REAL", "FLOA", "DOUB")):
        return "DOUBLE"
    m = re.search(r"(?:DECIMAL|NUMERIC)\s*\((\d+)\s*,\s*(\d+)\)", d)
    if m:
        return f"DECIMAL({m.group(1)},{m.group(2)})"
    if "DECIMAL" in d or "NUMERIC" in d:
        return "DECIMAL(20,6)"
    if "BOOL" in d:
        return "TINYINT(1)"
    if "DATETIME" in d or "TIMESTAMP" in d:
        return "DATETIME"
    if "DATE" in d:
        return "DATE"
    if "TIME" in d:
        return "TIME"
    if "JSON" in d:
        return "JSON"
    return "TEXT"


class SqliteSource:
    def __init__(self, path: str) -> None:
        self.path = path
        self.con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.con.text_factory = lambda b: b.decode("utf-8", "replace")

    def tables(self) -> list[tuple[str, int]]:
        names = [r[0] for r in self.con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return [(n, self.con.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]) for n in names]

    def plan(self, table: str) -> dict:
        cols = self.con.execute(f'PRAGMA table_info("{table}")').fetchall()  # cid, name, type, notnull, dflt, pk
        idx = []
        for _seq, name, unique, origin, *_ in self.con.execute(f'PRAGMA index_list("{table}")').fetchall():
            if origin == "pk":
                continue
            icols = [r[2] for r in self.con.execute(f'PRAGMA index_info("{name}")').fetchall()]
            idx.append((name, bool(unique), icols))
        indexed = {c for _, _, ic in idx for c in ic}
        pk_cols = [c[1] for c in sorted(cols, key=lambda c: c[5]) if c[5]]
        defs = []
        for _cid, name, decl, notnull, dflt, pk in cols:
            ty = sqlite_type(decl, bool(pk), name in indexed)
            s = f"{q(name)} {ty}"
            if notnull or pk:
                s += " NOT NULL"
            if len(pk_cols) == 1 and pk and "INT" in (decl or "").upper():
                s += " AUTO_INCREMENT"
            elif dflt is not None and ty not in ("TEXT", "LONGBLOB", "JSON"):
                d = str(dflt)
                if d.upper() in ("CURRENT_TIMESTAMP", "CURRENT_DATE", "CURRENT_TIME"):
                    s += f" DEFAULT {d.upper()}" if ty == "DATETIME" else ""
                elif re.fullmatch(r"-?\d+(\.\d+)?", d) or re.fullmatch(r"'.*'", d, re.S):
                    s += f" DEFAULT {d}"
            defs.append(s)
        if pk_cols:
            defs.append(f"PRIMARY KEY ({', '.join(q(c) for c in pk_cols)})")
        fks = []
        for row in self.con.execute(f'PRAGMA foreign_key_list("{table}")').fetchall():
            # id, seq, table, from, to, on_update, on_delete, match
            fks.append(dict(id=row[0], ref=row[2], col=row[3], refcol=row[4], upd=row[5], dele=row[6]))
        return dict(columns=[c[1] for c in cols], defs=defs, indexes=idx, fks=fks,
                    types={c[1]: sqlite_type(c[2], bool(c[5]), c[1] in indexed) for c in cols})

    def rows(self, table: str):
        cur = self.con.execute(f'SELECT * FROM "{table}"')
        while True:
            chunk = cur.fetchmany(BATCH)
            if not chunk:
                return
            yield chunk


class CsvFolderSource:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.files = {db.safe_name(f.stem): f for f in sorted(self.path.glob("*.csv"))}

    def _read(self, f: Path):
        with open(f, newline="", encoding="utf-8-sig", errors="replace") as fh:
            sample = fh.read(65536)
            fh.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            return list(csv.reader(fh, dialect))

    def tables(self) -> list[tuple[str, int]]:
        out = []
        for name, f in self.files.items():
            with open(f, encoding="utf-8-sig", errors="replace") as fh:
                out.append((name, max(sum(1 for _ in fh) - 1, 0)))
        return out

    def plan(self, table: str) -> dict:
        rows = self._read(self.files[table])
        header = [db.safe_name(h) or f"col{i + 1}" for i, h in enumerate(rows[0])] if rows else []
        body = rows[1:]
        types = {h: db.infer_type([r[i] if i < len(r) else "" for r in body[:2000]]) for i, h in enumerate(header)}
        defs = ["`id` INT AUTO_INCREMENT PRIMARY KEY"] if "id" not in header else []
        defs += [f"{q(h)} {types[h]}" + (" PRIMARY KEY" if h == "id" else "") for h in header]
        self._cache = (table, header, body)
        return dict(columns=header, defs=defs, indexes=[], fks=[], types=types)

    def rows(self, table: str):
        _, header, body = self._cache
        n = len(header)
        clean = [tuple((r[i] if i < len(r) and r[i] != "" else None) for i in range(n)) for r in body]
        for i in range(0, len(clean), BATCH):
            yield clean[i:i + BATCH]


# ---------------- the wizard ----------------

class MigrateScreen(ModalScreen[str | None]):
    """Returns the target database name when something was copied."""

    BINDINGS = [Binding("escape", "close_wizard", "Close")]

    def __init__(self) -> None:
        super().__init__()
        self.src = None
        self.done_db: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog designer"):
            yield Static("[b]Migration wizard[/b] — copy another database into MySQL")
            yield Label("1. Source")
            with Horizontal(classes="buttons left"):
                yield Button("Choose a SQLite file…", id="mg-sqlite", compact=True)
                yield Button("Choose a folder of CSV files…", id="mg-csv", compact=True)
                yield Button("🐘 PostgreSQL server…", id="mg-pg", compact=True)
                yield Button("▣ SQL Server…", id="mg-mssql", compact=True)
            yield Static("[dim]SQLite files end in .db, .sqlite or .sqlite3 (many apps and courses use them). "
                         "Each CSV file becomes a table. PostgreSQL and SQL Server: give the server's address and "
                         "login.[/dim]", id="mg-src")
            yield Label("2. Tables to copy")
            yield SelectionList(id="mg-tables")
            with Horizontal(classes="row"):
                with Vertical():
                    yield Label("3. Into MySQL database (created if new)")
                    yield Input(id="mg-target")
                with Vertical(classes="checks"):
                    yield Checkbox("Copy the data (not just the structure)", True, id="mg-data", compact=True)
                    yield Checkbox("Replace tables that already exist", False, id="mg-replace", compact=True)
            with Horizontal(classes="buttons"):
                yield Button("Start migration", variant="primary", id="mg-go", disabled=True)
                yield Button("Close", id="mg-close")
            yield RichLog(id="mg-log", wrap=True, markup=False, highlight=False)

    @on(Button.Pressed, "#mg-sqlite")
    def pick_sqlite(self) -> None:
        self.app.finder("file", lambda p: self.load_source(p, "sqlite"), "Choose a SQLite database file")

    @on(Button.Pressed, "#mg-csv")
    def pick_csv(self) -> None:
        self.app.finder("folder", lambda p: self.load_source(p, "csv"), "Choose a folder with .csv files")

    @on(Button.Pressed, "#mg-pg")
    def pick_pg(self) -> None:
        self.ask_server("PostgreSQL", "5432", "postgres", "public")

    @on(Button.Pressed, "#mg-mssql")
    def pick_mssql(self) -> None:
        self.ask_server("SQL Server", "1433", "sa", "dbo")

    def ask_server(self, kind: str, port: str, user: str, schema: str) -> None:
        from workbench import FormScreen

        def got(v) -> None:
            if not v:
                return
            if not v["database"].strip():
                self.app.notify("Give the database name to copy from", severity="warning")
                return
            self.query_one("#mg-log", RichLog).write(Text(f"Connecting to {kind} at {v['host']}…", style="yellow"))
            self.connect_server(kind, v)
        self.app.push_screen(FormScreen(f"Copy from a {kind} database", [
            ("host", "Server address", "e.g. localhost or db.example.com", "localhost"),
            ("port", "Port", port, port),
            ("user", "User", user, user),
            ("pw", "Password", "", ""),
            ("database", "Database to copy from", "e.g. shop", ""),
            ("schema", "Schema", schema, schema)],
            "Only reads from that server — nothing there is changed. Tables become MySQL tables; types are "
            "converted to the closest MySQL type.", "Connect"), got)

    @work(thread=True, exclusive=True, group="migrate-connect")
    def connect_server(self, kind: str, v: dict) -> None:
        import migrate_servers as ms
        try:
            port = int(v["port"] or 0)
            cls = ms.PostgresSource if kind == "PostgreSQL" else ms.MssqlSource
            src = cls(v["host"].strip(), port, v["user"].strip(), v["pw"], v["database"].strip(),
                      v["schema"].strip())
            tabs = src.tables()
        except Exception as e:
            msg = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
            self.say(f"Can't connect to {kind}: {msg}", "red")
            return
        self.app.call_from_thread(self.show_source, src, tabs, f"{kind}: {src.label}", v["database"].strip())

    def load_source(self, path: str, kind: str) -> None:
        log = self.query_one("#mg-log", RichLog)
        try:
            src = SqliteSource(path) if kind == "sqlite" else CsvFolderSource(path)
            tabs = src.tables()
        except Exception as e:
            log.write(Text(f"Can't read {path}: {e}", style="red"))
            return
        self.show_source(src, tabs, f"{path}  ({'SQLite' if kind == 'sqlite' else 'CSV folder'})", Path(path).stem)

    def show_source(self, src, tabs: list, label: str, name: str) -> None:
        log = self.query_one("#mg-log", RichLog)
        self.src = src
        if not tabs:
            log.write(Text("No tables found there.", style="yellow"))
            return
        self.query_one("#mg-src", Static).update(f"📦 {label}, {len(tabs)} tables")
        sl = self.query_one("#mg-tables", SelectionList)
        sl.clear_options()
        for name, n in tabs:
            sl.add_option((f"{name}  ({n} rows)", name, True))
        self.query_one("#mg-target", Input).value = db.safe_name(name)
        self.query_one("#mg-go", Button).disabled = False

    @on(Button.Pressed, "#mg-go")
    def start(self) -> None:
        target = db.safe_name(self.query_one("#mg-target", Input).value)
        tables = list(self.query_one("#mg-tables", SelectionList).selected)
        if not tables:
            self.app.notify("Tick at least one table", severity="warning")
            return
        self.query_one("#mg-go", Button).disabled = True
        self.run_migration(target, tables, self.query_one("#mg-data", Checkbox).value,
                           self.query_one("#mg-replace", Checkbox).value)

    def say(self, msg: str, style: str = "") -> None:
        self.app.call_from_thread(self.query_one("#mg-log", RichLog).write, Text(msg, style=style))

    @work(thread=True, exclusive=True, group="migrate")
    def run_migration(self, target: str, tables: list[str], copy_data: bool, replace: bool) -> None:
        import pymysql
        src = self.src
        try:
            db.execute(f"CREATE DATABASE IF NOT EXISTS {q(target)}")
            existing = {t for t, _ in db.tables(target)}
        except Exception as e:
            self.say(f"Can't create database {target}: {e}", "red")
            return
        plans, copied, failed = {}, 0, 0
        with db.conn(target) as c, c.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS = 0")
            for t in tables:
                try:
                    plan = src.plan(t)
                except Exception as e:
                    self.say(f"✗ {t}: can't read it ({e})", "red")
                    failed += 1
                    continue
                if t in existing and not replace:
                    self.say(f"– {t}: already exists in {target}, skipped (tick 'Replace' to overwrite)", "yellow")
                    continue
                try:
                    cur.execute(f"DROP TABLE IF EXISTS {q(t)}")
                    cur.execute(f"CREATE TABLE {q(t)} (\n  " + ",\n  ".join(plan["defs"]) + "\n)")
                except pymysql.err.MySQLError as e:
                    self.say(f"✗ {t}: CREATE TABLE failed: {e.args[1] if len(e.args) > 1 else e}", "red")
                    failed += 1
                    continue
                plans[t] = plan
                n_ok = n_bad = 0
                first_err = ""
                if copy_data:
                    cols = ", ".join(q(col) for col in plan["columns"])
                    ins = f"INSERT INTO {q(t)} ({cols}) VALUES ({', '.join(['%s'] * len(plan['columns']))})"
                    for chunk in src.rows(t):
                        try:
                            cur.executemany(ins, chunk)
                            n_ok += len(chunk)
                        except pymysql.err.MySQLError:
                            for r in chunk:  # find the bad rows, keep the good ones
                                try:
                                    cur.execute(ins, r)
                                    n_ok += 1
                                except pymysql.err.MySQLError as e:
                                    n_bad += 1
                                    first_err = first_err or (e.args[1] if len(e.args) > 1 else str(e))
                for name, unique, icols in plan["indexes"]:
                    ic = ", ".join(q(x) + ("(191)" if "TEXT" in plan["types"].get(x, "") or "BLOB" in plan["types"].get(x, "") else "") for x in icols)
                    try:
                        cur.execute(f"CREATE {'UNIQUE ' if unique else ''}INDEX {q(db.safe_name(name))} ON {q(t)} ({ic})")
                    except pymysql.err.MySQLError as e:
                        self.say(f"   index {name} skipped: {e.args[1] if len(e.args) > 1 else e}", "yellow")
                copied += 1
                msg = f"✓ {t}: {len(plan['columns'])} columns" + (f", {n_ok} rows" if copy_data else "")
                self.say(msg + (f", {n_bad} rows skipped (first problem: {first_err})" if n_bad else ""),
                         "yellow" if n_bad else "green")
            for t, plan in plans.items():  # foreign keys last, when every table exists
                groups: dict[int, list[dict]] = {}
                for fk in plan["fks"]:
                    groups.setdefault(fk["id"], []).append(fk)
                for fid, parts in groups.items():
                    ref = parts[0]["ref"]
                    refcols = [p["refcol"] for p in parts]
                    if any(rc is None for rc in refcols):
                        refcols = db.primary_key(target, ref)
                    rule = lambda r: r if r in ("CASCADE", "SET NULL", "RESTRICT", "NO ACTION") else "RESTRICT"  # noqa
                    sql = (f"ALTER TABLE {q(t)} ADD CONSTRAINT {q(f'fk_{t}_{fid}')} FOREIGN KEY "
                           f"({', '.join(q(p['col']) for p in parts)}) REFERENCES {q(ref)} "
                           f"({', '.join(q(x) for x in refcols)}) ON DELETE {rule(parts[0]['dele'])} "
                           f"ON UPDATE {rule(parts[0]['upd'])}")
                    try:
                        cur.execute(sql)
                        self.say(f"  🔗 {t}.{parts[0]['col']} → {ref}", "magenta")
                    except pymysql.err.MySQLError as e:
                        self.say(f"  relationship {t} → {ref} skipped: {e.args[1] if len(e.args) > 1 else e}",
                                 "yellow")
            cur.execute("SET FOREIGN_KEY_CHECKS = 1")
        self.say(f"\nDone: {copied} table(s) copied into {target}" + (f", {failed} failed" if failed else "") +
                 ". Close this window to see them in the 🗄 Database tab.", "bold green" if not failed else "bold yellow")
        self.done_db = target if copied else self.done_db
        self.app.call_from_thread(setattr, self.query_one("#mg-go", Button), "disabled", False)

    @on(Button.Pressed, "#mg-close")
    def action_close_wizard(self) -> None:
        self.dismiss(self.done_db)
