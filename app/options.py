"""Options file (my.cnf) editor, like Workbench's 'Options File' page."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, DataTable, Input, Select, Static, TabPane

import db
import design

# name, group, kind (bool | int | size | float | choice:a,b | text), default shown, explanation
CATALOG = [
    ("port", "Networking", "int:1:65535", "3306", "TCP port MySQL listens on. Programs must use the same port."),
    ("bind_address", "Networking", "text", "*", "Which network address to listen on. 127.0.0.1 = only this Mac "
     "(safe). 0.0.0.0 = other computers can connect too."),
    ("mysqlx_bind_address", "Networking", "text", "*", "Same as bind-address, for the X Protocol (port 33060)."),
    ("max_connections", "Networking", "int:1:100000", "151", "How many clients can be connected at once."),
    ("skip_name_resolve", "Networking", "bool", "OFF", "Don't look up client host names (faster logins). Users "
     "must then be defined by IP, e.g. 'user'@'127.0.0.1', not 'localhost' over TCP."),
    ("wait_timeout", "Networking", "int:1:31536000", "28800", "Seconds an idle connection is kept before MySQL "
     "closes it."),
    ("max_allowed_packet", "Networking", "size", "64M", "Biggest single query or row MySQL accepts. Raise it for "
     "big imports or large BLOBs."),
    ("innodb_buffer_pool_size", "Memory", "size", "128M", "The most important memory setting: RAM used to cache "
     "table data and indexes. On a laptop 256M–1G is plenty."),
    ("innodb_redo_log_capacity", "Memory", "size", "100M", "Space for the redo log. Bigger = faster heavy writes, "
     "slower crash recovery."),
    ("tmp_table_size", "Memory", "size", "16M", "In-memory size for temporary tables (GROUP BY, DISTINCT…) "
     "before they spill to disk."),
    ("max_heap_table_size", "Memory", "size", "16M", "Maximum size of MEMORY tables; keep equal to "
     "tmp_table_size."),
    ("sort_buffer_size", "Memory", "size", "256K", "Memory for each sort (ORDER BY). Per connection — keep small."),
    ("join_buffer_size", "Memory", "size", "256K", "Memory for joins that can't use an index. Per join — keep "
     "small; add indexes instead."),
    ("innodb_flush_log_at_trx_commit", "InnoDB", "choice:1,2,0", "1", "1 = safest (every commit is on disk). "
     "2 or 0 = faster but the last second of commits can be lost in a crash."),
    ("innodb_file_per_table", "InnoDB", "bool", "ON", "Each table gets its own .ibd file (lets OPTIMIZE give "
     "space back)."),
    ("default_storage_engine", "InnoDB", "choice:InnoDB,MyISAM,MEMORY", "InnoDB", "Engine for new tables when "
     "CREATE TABLE doesn't say. Keep InnoDB (transactions + foreign keys)."),
    ("slow_query_log", "Logging", "bool", "OFF", "Record slow queries in the slow log (see 📜 Server logs)."),
    ("long_query_time", "Logging", "float:0:31536000", "10", "Seconds a query must take to count as slow."),
    ("log_queries_not_using_indexes", "Logging", "bool", "OFF", "Also log queries that scan a whole table, "
     "even if fast. Good for finding missing indexes."),
    ("general_log", "Logging", "bool", "OFF", "Record every query. Only for debugging — it grows fast."),
    ("log_error_verbosity", "Logging", "choice:1,2,3", "2", "Error log detail: 1 errors, 2 + warnings, "
     "3 + notes."),
    ("character_set_server", "SQL", "choice:utf8mb4,latin1,utf8mb3,ascii", "utf8mb4", "Default character set "
     "for new databases. utf8mb4 supports every language and emoji."),
    ("collation_server", "SQL", "text", "utf8mb4_0900_ai_ci", "How text is compared and sorted (ai = accent-"
     "insensitive, ci = case-insensitive)."),
    ("sql_mode", "SQL", "text", "ONLY_FULL_GROUP_BY,STRICT_TRANS_TABLES,…", "Rules MySQL enforces. Strict modes "
     "reject bad data instead of silently changing it. Leave unset to use the safe defaults."),
    ("default_time_zone", "SQL", "text", "SYSTEM", "Time zone for NOW() etc. e.g. '+05:30' or SYSTEM."),
    ("event_scheduler", "SQL", "choice:ON,OFF", "ON", "Run scheduled events (CREATE EVENT)."),
    ("local_infile", "SQL", "bool", "OFF", "Allow LOAD DATA LOCAL INFILE (loading files from the client). "
     "Needed for fast CSV imports."),
    ("lower_case_table_names", "SQL", "choice:0,1,2", "2", "⚠ How table names are stored. Can only be set when "
     "the data folder is first created — changing it later stops MySQL from starting."),
    ("require_secure_transport", "Security", "bool", "OFF", "Refuse connections without SSL/TLS "
     "(socket connections still work)."),
    ("max_connect_errors", "Security", "int:1:4294967295", "100", "Block a host after this many broken "
     "connection attempts in a row."),
]
GROUPS = ["All"] + list(dict.fromkeys(g for _, g, *_ in CATALOG))
DANGEROUS = {"lower_case_table_names"}
SIZE_RE = re.compile(r"^\d+(\.\d+)?[KMGkmg]?$")


def norm(name: str) -> str:
    return name.strip().replace("-", "_").lower()


def parse(text: str) -> dict[str, tuple[int, str | None, bool]]:
    """Options in [mysqld]: norm name -> (line index, value or None for flags, commented out?)."""
    out: dict[str, tuple[int, str | None, bool]] = {}
    section = ""
    for i, line in enumerate(text.splitlines()):
        m = re.match(r"^\s*\[([^\]]+)\]", line)
        if m:
            section = m.group(1).strip().lower()
            continue
        if section not in ("mysqld", "server"):
            continue
        m = re.match(r"^\s*(#\s*)?([A-Za-z][A-Za-z0-9_\-.]*)\s*(?:=\s*(.*?))?\s*$", line)
        if not m:
            continue
        name = norm(m.group(2))
        commented = bool(m.group(1))
        if commented and name in out and not out[name][2]:
            continue  # an active line wins over a commented one
        val = m.group(3)
        if val is not None:
            val = val.strip().strip('"').strip("'")
        out[name] = (i, val, commented)
    return out


def set_option(text: str, name: str, value: str | None, enabled: bool) -> str:
    """Return the new file text with one option changed (added under [mysqld] if missing)."""
    lines = text.splitlines()
    found = parse(text).get(norm(name))
    shown = name.replace("_", "-") if name in ("bind_address", "mysqlx_bind_address") else name
    if value is None or value == "":
        new = shown
    else:
        new = f"{shown} = {value}"
    if not enabled:
        new = "# " + new
    if found:
        lines[found[0]] = new
    else:
        if not enabled:
            return text
        at = next((i for i, ln in enumerate(lines) if re.match(r"^\s*\[mysqld\]", ln, re.I)), None)
        if at is None:
            lines += ["", "[mysqld]", new]
        else:
            end = at + 1
            while end < len(lines) and not re.match(r"^\s*\[", lines[end]):
                end += 1
            while end > at + 1 and not lines[end - 1].strip():
                end -= 1
            lines.insert(end, new)
    return "\n".join(lines) + "\n"


def validate(text: str) -> str | None:
    """Ask mysqld whether this config is valid; returns the problem, or None if OK (or can't check)."""
    mysqld = shutil.which("mysqld")
    if not mysqld:
        return None
    fd, path = tempfile.mkstemp(suffix=".cnf")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    try:
        r = subprocess.run([mysqld, f"--defaults-file={path}", "--validate-config"],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        os.unlink(path)
    errs = [re.sub(r"^.*?\[Server\]\s*", "", ln) for ln in (r.stdout + r.stderr).splitlines()
            if "[ERROR]" in ln and "Aborting" not in ln]
    return "\n".join(errs) or None


def check_value(kind: str, v: str) -> str | None:
    if kind == "bool":
        return None if v.upper() in ("ON", "OFF", "1", "0") else "use ON or OFF"
    if kind == "size":
        return None if SIZE_RE.match(v) else "a number, optionally ending in K, M or G (e.g. 256M)"
    if kind.startswith(("int:", "float:")):
        typ, lo, hi = kind.split(":")
        try:
            n = int(v) if typ == "int" else float(v)
        except ValueError:
            return f"a {'whole ' if typ == 'int' else ''}number"
        return None if float(lo) <= n <= float(hi) else f"between {lo} and {hi}"
    if kind.startswith("choice:"):
        ch = kind[7:].split(",")
        return None if v in ch else "one of " + ", ".join(ch)
    return None


class OptionScreen(ModalScreen[tuple[bool, str] | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, name: str, kind: str, about: str, default: str, current: tuple | None,
                 running: str) -> None:
        super().__init__()
        self.opt, self.kind, self.about, self.default, self.cur, self.running = \
            name, kind, about, default, current, running

    def compose(self) -> ComposeResult:
        on_ = bool(self.cur and not self.cur[2])
        val = (self.cur[1] if self.cur and self.cur[1] is not None else
               ("ON" if self.cur else self.running or self.default))
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]{self.opt}[/b]")
            yield Static(Text(self.about), classes="msg")
            if self.opt in DANGEROUS:
                yield Static(Text("⚠ Changing this on an existing server can stop MySQL from starting.",
                                  style="bold " + design.RED))
            yield Static(Text(f"Running now: {self.running or '?'}    MySQL default: {self.default}",
                              style=design.MUTED))
            yield Checkbox("Set it in my.cnf (unticked = use MySQL's default)", on_, id="o-on")
            if self.kind == "bool":
                yield Select([("ON", "ON"), ("OFF", "OFF")], value="ON" if str(val).upper() in ("ON", "1")
                             else "OFF", allow_blank=False, id="o-val")
            elif self.kind.startswith("choice:"):
                ch = self.kind[7:].split(",")
                yield Select([(c, c) for c in ch], value=val if val in ch else ch[0], allow_blank=False, id="o-val")
            else:
                yield Input(str(val), id="o-val")
            yield Static("", id="o-err")
            with Horizontal(classes="buttons"):
                yield Button("Save to my.cnf", variant="primary", id="o-ok")
                yield Button("Cancel", id="o-cancel")

    @on(Button.Pressed, "#o-ok")
    def ok(self) -> None:
        w = self.query_one("#o-val")
        v = str(w.value).strip()
        on_ = self.query_one("#o-on", Checkbox).value
        if on_:
            bad = check_value(self.kind, v)
            if bad:
                self.query_one("#o-err", Static).update(Text(f"✗ {self.opt} should be {bad}.", style=design.RED))
                return
        self.dismiss((on_, v))

    @on(Button.Pressed, "#o-cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class OptionsPane(TabPane):
    def __init__(self) -> None:
        super().__init__("⚙ Options file", id="options-pane")
        self.path = os.path.expanduser(db.ACTIVE["mgmt"].get("config_file") or "")
        self.text = ""
        self.backed_up = False
        self.rows: list[tuple] = []

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar"):
            yield Select([(g, g) for g in GROUPS], value="All", allow_blank=False, compact=True, id="op-group")
            yield Input(placeholder="search options", id="op-search", compact=True)
            yield Button("✎ Change…", id="op-edit", compact=True)
            yield Button("Edit raw file…", id="op-raw", compact=True)
            yield Button("⟳ Restart MySQL to apply", id="op-restart", compact=True)
            yield Button("↻ Reload", id="op-reload", compact=True)
        yield Static("", id="op-file", classes="r-note")
        yield DataTable(id="op-grid", cursor_type="row", zebra_stripes=True)
        yield Static("", id="op-about", classes="status")

    def on_mount(self) -> None:
        g = self.query_one("#op-grid", DataTable)
        g.add_columns("Option", "Group", "In my.cnf", "Running now", "")
        self.load()

    @property
    def editable(self) -> bool:
        return (db.ACTIVE["method"] != "ssh" and bool(self.path) and os.path.exists(self.path)
                and os.access(self.path, os.W_OK))

    def running(self) -> dict[str, str]:
        try:
            _, rows = db.query("SHOW GLOBAL VARIABLES")
            return {k.lower(): str(v) for k, v in rows}
        except Exception:
            return {}

    @on(Button.Pressed, "#op-reload")
    def load(self) -> None:
        if not self.path:
            self.query_one("#op-file", Static).update(Text(
                " No options file set — Connections → Server Management → options file.", style=design.RED))
            return
        try:
            from conn_ui import read_remote_or_local
            self.text = read_remote_or_local(db.ACTIVE, self.path)
        except OSError as e:
            self.text = ""
            self.query_one("#op-file", Static).update(Text(f" Can't read {self.path}: {e}", style=design.RED))
        else:
            self.query_one("#op-file", Static).update(Text(
                f" {self.path}" + ("" if self.editable else "  (read only here)") +
                "  ·  changes are checked with mysqld --validate-config and take effect after a restart",
                style=design.MUTED))
        self.fill()

    @on(Select.Changed, "#op-group")
    @on(Input.Changed, "#op-search")
    def fill(self) -> None:
        file_opts = parse(self.text)
        run = self.running()
        group = self.query_one("#op-group", Select).value
        needle = self.query_one("#op-search", Input).value.strip().lower()
        known = {n for n, *_ in CATALOG}
        rows = list(CATALOG) + [(n, "Other", "text", "", "Set in your my.cnf (not in this app's list).")
                                for n in file_opts if n not in known]
        g = self.query_one("#op-grid", DataTable)
        keep = g.cursor_row
        g.clear()
        self.rows = []
        for name, grp, kind, default, about in rows:
            if group != "All" and grp != group:
                continue
            if needle and needle not in name and needle not in about.lower():
                continue
            cur = file_opts.get(name)
            live = run.get(name, "")
            if cur and not cur[2]:
                infile = Text(cur[1] if cur[1] is not None else "(on)", style="bold " + design.ORANGE)
                fv = (cur[1] or "ON")
                pending = live and not same(fv, live, kind)
                mark = Text("⟳ restart needed", style=design.YELLOW) if pending else Text("✓", style=design.MINT)
            else:
                infile = Text("default" + (" (commented out)" if cur else ""), style=design.MUTED)
                mark = Text("")
            g.add_row(Text(name, style="bold"), grp, infile, live[:40], mark)
            self.rows.append((name, grp, kind, default, about, cur, live))
        if self.rows:
            g.move_cursor(row=min(max(keep, 0), len(self.rows) - 1))

    @on(DataTable.RowHighlighted, "#op-grid")
    def highlighted(self) -> None:
        r = self.selected()
        if r:
            name, grp, kind, default, about, cur, live = r
            self.query_one("#op-about", Static).update(Text.assemble((name, "bold " + design.ORANGE), "  ", about,
                                                                     (f"   (default {default})" if default else "",
                                                                      design.MUTED)))

    def selected(self):
        i = self.query_one("#op-grid", DataTable).cursor_row
        return self.rows[i] if 0 <= i < len(self.rows) else None

    @on(DataTable.RowSelected, "#op-grid")
    @on(Button.Pressed, "#op-edit")
    def edit(self) -> None:
        r = self.selected()
        if not r:
            return
        if not self.editable:
            self.app.notify("This options file can't be changed from here (remote or not writable).",
                            severity="warning")
            return
        name, grp, kind, default, about, cur, live = r

        def done(res):
            if res is None:
                return
            on_, v = res
            new = set_option(self.text, name, None if kind == "bool" and v == "ON" and cur and cur[1] is None
                             else v, on_)
            self.save(new, f"{name} = {v}" if on_ else f"{name} back to default")
        self.app.push_screen(OptionScreen(name, kind, about, default, cur, live), done)

    def save(self, new: str, what: str) -> bool:
        if new == self.text:
            return True
        problem = validate(new)
        if problem:
            self.app.notify(f"Not saved — MySQL would refuse this:\n{problem}", severity="error", timeout=15)
            return False
        if not self.backed_up:
            bak = f"{self.path}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
            shutil.copy2(self.path, bak)
            self.backed_up = True
            self.app.notify(f"Backup of the original: {os.path.basename(bak)}", timeout=6)
        with open(self.path, "w") as f:
            f.write(new)
        self.text = new
        self.app.notify(f"✓ Saved {what}. Press ⟳ Restart MySQL to apply.")
        self.fill()
        return True

    @on(Button.Pressed, "#op-raw")
    def raw(self) -> None:
        from conn_ui import FileScreen

        def saved(new):
            if new is not None:
                self.save(new if new.endswith("\n") else new + "\n", "the file")
        self.app.push_screen(FileScreen(f"Options file: {self.path}", self.text, self.editable,
                                        "Settings MySQL reads when it starts. Lines starting with # are notes."),
                             saved)

    @on(Button.Pressed, "#op-restart")
    def restart(self) -> None:
        from workbench import ConfirmScreen

        def go(yes):
            if yes:
                self.restart_worker()
        self.app.push_screen(ConfirmScreen("Restart MySQL?", "Everyone connected is disconnected for a few "
                                           "seconds, then MySQL starts with the new settings.", "Restart",
                                           danger=True), go)

    def restart_worker(self) -> None:
        def job():
            from conn_ui import mgmt_run
            ok, out = mgmt_run(db.ACTIVE, "restart")
            for _ in range(40):
                try:
                    db.query("SELECT 1")
                    break
                except Exception:
                    time.sleep(0.5)
            else:
                ok, out = False, out + "\nMySQL did not come back — check 📜 Server logs (error log)."
            self.app.call_from_thread(self.app.notify, ("✓ Restarted" if ok else out[-300:]),
                                      severity="information" if ok else "error", timeout=10)
            self.app.call_from_thread(self.fill)
        self.run_worker(job, thread=True, exclusive=True, group="restart")


def same(file_value: str, live: str, kind: str) -> bool:
    a, b = str(file_value).strip().upper(), str(live).strip().upper()
    if kind == "bool":
        return (a in ("ON", "1", "")) == (b in ("ON", "1"))
    if kind == "size":
        def num(s):
            m = re.match(r"^(\d+(?:\.\d+)?)([KMG]?)$", s)
            return float(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[m.group(2)] if m else s
        return num(a) == num(b)
    if kind.startswith("float"):
        try:
            return float(a) == float(b)
        except ValueError:
            return a == b
    return a == b
