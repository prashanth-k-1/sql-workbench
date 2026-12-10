"""Scripting shell and plugins (Workbench: Scripting ▸ Scripting Shell, and the Plugins menu).

The shell is a Python prompt with `sp`, a small API for this app:
    sp.query("SELECT …")         -> (columns, rows)        sp.show(sp.query("SELECT …"))  draws it
    sp.execute("UPDATE …")       -> rows changed           sp.databases(), sp.tables(), sp.columns("t")
    sp.db / sp.use("shop")       current database          sp.editor / sp.set_editor("…") / sp.insert("…")
    sp.run("SELECT …")           run SQL like ⌥R           sp.notify("hi")

Plugins are .py files in ~/.config/sql-practice/plugins/ with NAME, DESCRIPTION and run(sp). They appear in
the 🧩 Plugins menu."""

from __future__ import annotations

import codeop
import contextlib
import io
import subprocess
import threading
import traceback
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Input, RichLog, Static, TabPane

import db
import design

from paths import DATA
PLUGINS = DATA / "plugins"

EXAMPLES = {
    "row_counts.py": '''"""Example plugin: how many rows each table of the current database has."""
NAME = "Row counts of every table"
DESCRIPTION = "Counts the rows of each table in the current database (exact COUNT(*))."


def run(sp):
    rows = []
    for t in sp.tables():
        cols, r = sp.query(f"SELECT COUNT(*) FROM `{t}`")
        rows.append((t, r[0][0]))
    sp.show((["table", "rows"], sorted(rows, key=lambda x: -x[1])))
''',
    "tables_markdown.py": '''"""Example plugin: put a Markdown list of the tables and their columns into the editor."""
NAME = "Describe tables as Markdown (into the editor)"
DESCRIPTION = "Writes every table of the current database and its columns as a Markdown comment block."


def run(sp):
    lines = [f"/* Tables of {sp.db}", ""]
    for t in sp.tables():
        lines.append(f"## {t}")
        for c in sp.columns(t):
            lines.append(f"- {c['name']}  {c['type']}{'  (PK)' if c['key'] == 'PRI' else ''}")
        lines.append("")
    lines.append("*/")
    sp.insert("\\n".join(lines))
    sp.notify("Table list added to the editor")
''',
}

TEMPLATE = '''"""My plugin."""
NAME = "My plugin"
DESCRIPTION = "What it does, in one line."


def run(sp):
    # sp.query / sp.execute / sp.tables() / sp.columns(t) / sp.show(...) / sp.insert(...) / sp.notify(...)
    cols, rows = sp.query("SELECT NOW()")
    sp.notify(f"The server time is {rows[0][0]}")
'''


def ensure_plugins() -> None:
    if not PLUGINS.exists():
        PLUGINS.mkdir(parents=True)
        for name, text in EXAMPLES.items():
            (PLUGINS / name).write_text(text)


def list_plugins() -> list[dict]:
    """[{file, name, description, error}] — read without running anything but the module top level."""
    ensure_plugins()
    out = []
    for f in sorted(PLUGINS.glob("*.py")):
        if f.name.startswith("_"):
            continue
        info = {"file": f, "name": f.stem, "description": "", "error": None}
        try:
            ns = load_plugin(f)
            info["name"] = str(ns.get("NAME", f.stem))
            info["description"] = str(ns.get("DESCRIPTION", ""))
            if not callable(ns.get("run")):
                info["error"] = "has no run(sp) function"
        except Exception as e:
            info["error"] = f"{type(e).__name__}: {e}"
        out.append(info)
    return out


def load_plugin(path: Path) -> dict:
    ns: dict = {"__file__": str(path), "__name__": f"plugin_{path.stem}"}
    exec(compile(path.read_text(), str(path), "exec"), ns)
    return ns


class SP:
    """The API a script or plugin gets. Safe to call from the script thread."""

    def __init__(self, app, out) -> None:
        self.app, self._out = app, out

    # --- UI helpers (hop to the UI thread when needed) ---
    def _ui(self, fn, *a):
        if threading.get_ident() == getattr(self.app, "_thread_id", None):
            return fn(*a)
        return self.app.call_from_thread(fn, *a)

    def notify(self, msg: str) -> None:
        self._ui(self.app.notify, str(msg))

    def print(self, *a) -> None:
        self._out(Text(" ".join(str(x) for x in a)))

    def show(self, result) -> None:
        from results import text_table
        cols, rows = result
        rows = list(rows)
        for line in text_table(list(cols), rows[:500], len(rows)):
            self._out(line)

    # --- database ---
    @property
    def db(self) -> str:
        return self.app.db

    def use(self, name: str) -> None:
        self._ui(self.app.set_db, name)

    def _other(self):
        import engines
        return None if engines.is_mysql(db.ACTIVE) else engines

    def query(self, sql: str, args=None, database: str | None = None):
        e = self._other()
        if e:
            with e.open_conn(db.ACTIVE, db.password(), database or self.app.db or None) as c, c.cursor() as cur:
                cur.execute(sql, args)
                return [d[0] for d in cur.description or []], cur.fetchall() if cur.description else []
        return db.query(sql, args, database or self.app.db or None)

    def execute(self, sql: str, args=None, database: str | None = None) -> int:
        e = self._other()
        if e:
            with e.open_conn(db.ACTIVE, db.password(), database or self.app.db or None) as c, c.cursor() as cur:
                return cur.execute(sql, args)
        return db.execute(sql, args, database or self.app.db or None)

    def databases(self) -> list[str]:
        e = self._other()
        if e:
            with e.open_conn(db.ACTIVE, db.password(), self.app.db or None) as c:
                return e.databases(c)
        return db.databases()

    def _catalog(self, database):
        e = self._other()
        with e.open_conn(db.ACTIVE, db.password(), database or self.app.db or None) as c:
            return e.catalog(c)

    def tables(self, database: str | None = None) -> list[str]:
        if self._other():
            return [t for tabs in self._catalog(database).values() for t, i in tabs.items() if i["kind"] == "table"]
        return [t for t, ty in db.tables(database or self.app.db) if ty == "BASE TABLE"]

    def columns(self, table: str, database: str | None = None) -> list[dict]:
        if self._other():
            for tabs in self._catalog(database).values():
                if table in tabs:
                    return [dict(name=n, type=t, key="PRI" if pk else "") for n, t, pk in tabs[table]["columns"]]
            return []
        return db.columns(database or self.app.db, table)

    # --- editor ---
    @property
    def editor(self) -> str:
        return self._ui(lambda: self.app.editor.text)

    def set_editor(self, text: str) -> None:
        def go():
            self.app.editor.text = text
        self._ui(go)

    def insert(self, text: str) -> None:
        def go():
            was = self.app.focused
            self.app.insert_into_editor(text)
            if was is not None and was.id == "sc-in":        # typed in the shell: stay in the shell
                self.app.query_one("#work").active = "scripting-pane"
                was.focus()
        self._ui(go)

    def run(self, sql: str) -> None:
        def go():
            self.app.query_one("#work").active = "editor-tab"
            self.app.start_run(sql, "script", None)
        self._ui(go)

    def __repr__(self) -> str:
        return "<sp: query execute databases tables columns show db use editor set_editor insert run notify>"


class ScriptingPane(TabPane):
    def __init__(self) -> None:
        super().__init__("🐍 Scripting", id="scripting-pane")
        self.buffer: list[str] = []
        self.history: list[str] = []
        self.hpos = 0
        self.busy = False
        self.ns: dict = {}

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar", id="sc-bar"):
            yield Button("🧩 Plugins…", id="sc-plugins", compact=True)
            yield Button("＋ New plugin", id="sc-new", compact=True)
            yield Button("📂 Plugins folder", id="sc-folder", compact=True)
            yield Button("⌫ Clear", id="sc-clear", compact=True)
            yield Button("↺ Reset", id="sc-reset", compact=True, tooltip="Forget the variables you made")
        yield RichLog(id="sc-out", wrap=True, markup=False, highlight=False)
        with Horizontal(id="sc-inrow"):
            yield Static(">>>", id="sc-prompt")
            yield Input(placeholder="Python — try: sp.show(sp.query('SHOW TABLES'))", id="sc-in")

    def on_mount(self) -> None:
        self.reset()
        self.query_one("#sc-in", Input).focus()

    @property
    def out(self) -> RichLog:
        return self.query_one("#sc-out", RichLog)

    def write(self, t) -> None:
        if threading.get_ident() == getattr(self.app, "_thread_id", None):
            self.out.write(t)
        else:
            self.app.call_from_thread(self.out.write, t)

    @on(Button.Pressed, "#sc-reset")
    def reset(self) -> None:
        self.ns = {"sp": SP(self.app, self.write), "__name__": "__console__"}
        self.buffer = []
        self.out.write(Text.assemble(("Python scripting shell", f"bold {design.ORANGE}"),
                                     ("  — `sp` is this app. Type sp for the list of functions.\n", design.MUTED),
                                     ("  sp.show(sp.query('SELECT …'))   sp.tables()   sp.insert('-- text')   "
                                      "sp.run('SELECT 1')\n", design.MUTED),
                                     ("  Multi-line blocks: end the block with an empty line. "
                                      "↑/↓ history.", design.MUTED)))

    @on(Button.Pressed, "#sc-clear")
    def clear(self) -> None:
        self.out.clear()

    def on_key(self, event) -> None:
        inp = self.query_one("#sc-in", Input)
        if not inp.has_focus or not self.history or event.key not in ("up", "down"):
            return
        event.stop()
        self.hpos = max(0, self.hpos - 1) if event.key == "up" else min(len(self.history), self.hpos + 1)
        inp.value = self.history[self.hpos] if self.hpos < len(self.history) else ""
        inp.cursor_position = len(inp.value)

    @on(Input.Submitted, "#sc-in")
    def submitted(self, e: Input.Submitted) -> None:
        if self.busy:
            self.app.notify("Still running the last command…", severity="warning")
            return
        line = e.value
        e.input.value = ""
        if line.strip():
            self.history.append(line)
        self.hpos = len(self.history)
        self.out.write(Text(("... " if self.buffer else ">>> ") + line, style=design.BLUE))
        self.buffer.append(line)
        src = "\n".join(self.buffer)
        try:
            code = codeop.compile_command(src, "<shell>", "single")
        except (SyntaxError, OverflowError, ValueError) as err:
            self.buffer = []
            self.query_one("#sc-prompt", Static).update(">>>")
            self.out.write(Text(f"{type(err).__name__}: {err}", style=design.RED))
            return
        if code is None or (len(self.buffer) > 1 and line.strip()):     # block not finished yet
            self.query_one("#sc-prompt", Static).update("...")
            return
        self.buffer = []
        self.query_one("#sc-prompt", Static).update(">>>")
        if src.strip():
            self.execute(code)

    @work(thread=True, group="scripting")
    def execute(self, code) -> None:
        self.busy = True
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                exec(code, self.ns)
        except SystemExit:
            self.write(Text("(exit() does nothing here — close the tab instead)", style=design.MUTED))
        except Exception as e:
            lines = traceback.format_exception(type(e), e, e.__traceback__.tb_next)   # skip this shell's frame
            self.write(Text("".join(lines[-6:]).rstrip(), style=design.RED))
        finally:
            self.busy = False
        text = buf.getvalue().rstrip("\n")
        if text:
            self.write(Text(text))

    # ----- plugins -----
    @on(Button.Pressed, "#sc-plugins")
    def plugins(self) -> None:
        open_plugins_menu(self.app, self)

    @on(Button.Pressed, "#sc-new")
    def new_plugin(self) -> None:
        ensure_plugins()
        n, f = 1, PLUGINS / "my_plugin.py"
        while f.exists():
            n += 1
            f = PLUGINS / f"my_plugin_{n}.py"
        f.write_text(TEMPLATE)
        self.app.open_file(f)
        self.app.notify(f"Made {f.name} — edit it, save, then pick it in 🧩 Plugins")

    @on(Button.Pressed, "#sc-folder")
    def folder(self) -> None:
        ensure_plugins()
        subprocess.run(["open", str(PLUGINS)], check=False)

    @work(thread=True, group="plugin")
    def run_plugin(self, info: dict) -> None:
        self.write(Text(f"🧩 {info['name']}", style=f"bold {design.ORANGE}"))
        try:
            ns = load_plugin(info["file"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ns["run"](SP(self.app, self.write))
            if buf.getvalue().strip():
                self.write(Text(buf.getvalue().rstrip()))
            self.write(Text("✓ done", style=design.GREEN))
        except Exception:
            tb = traceback.format_exc().splitlines()
            self.write(Text("\n".join([tb[0]] + tb[-4:]), style=design.RED))


def open_scripting(app) -> ScriptingPane:
    work_ = app.query_one("#work")
    if work_.query("#scripting-pane"):
        work_.active = "scripting-pane"
        return app.query_one("#scripting-pane", ScriptingPane)
    pane = ScriptingPane()
    app.run_worker(app._open_pane(pane))
    return pane


def open_plugins_menu(app, pane: ScriptingPane | None = None) -> None:
    from editor_tools import PickScreen
    plugs = list_plugins()
    items = [(str(i), f"{p['name']}" + (f"  — {p['description']}" if p["description"] else "")
              + (f"  ⚠ {p['error']}" if p["error"] else "")) for i, p in enumerate(plugs)]
    items.append(("shell", "🐍 Open the scripting shell"))

    def picked(k):
        if k is None:
            return
        target = pane or open_scripting(app)
        if k == "shell":
            return
        p = plugs[int(k)]
        if p["error"]:
            app.notify(f"{p['name']}: {p['error']}", severity="error")
            return

        def go():
            target.run_plugin(p)
        app.call_after_refresh(go) if pane else app.set_timer(0.4, go)
    app.push_screen(PickScreen(f"Plugins  ({PLUGINS})", items), picked)
