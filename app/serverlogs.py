"""Server logs pane: error log, slow query log, general query log."""

from __future__ import annotations

import os
import re
import subprocess
import time

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, Checkbox, Input, RichLog, Select, Static, TabPane

import db
import design

KINDS = [("Error log", "error"), ("Slow query log", "slow"), ("General query log (every query)", "general")]
ABOUT = {
    "error": "What MySQL writes while starting, stopping, crashing, or when something goes wrong.",
    "slow": "Queries that took longer than the limit below. Use it to find queries that need an index.",
    "general": "Every statement every client sends. Great for seeing what an app really runs — but it grows "
               "fast, so turn it off when you're done.",
}


def err_text(e: Exception) -> str:
    return e.args[1] if len(getattr(e, "args", ())) > 1 else str(e)


def colour(line: str, kind: str) -> Text:
    if kind == "error":
        if "[ERROR]" in line:
            return Text(line, style="bold " + design.RED)
        if "[Warning]" in line:
            return Text(line, style=design.YELLOW)
        if "[System]" in line:
            return Text(line, style=design.MUTED)
        return Text(line)
    if kind == "slow":
        if line.startswith("# Time:"):
            return Text(line, style="bold " + design.ORANGE)
        if line.startswith("# Query_time:"):
            m = re.search(r"Query_time: ([\d.]+)", line)
            t = Text(line, style=design.YELLOW)
            if m and float(m.group(1)) >= 1:
                t.stylize("bold " + design.RED, 0, len(line))
            return t
        if line.startswith("#") or line.startswith("SET timestamp") or line.startswith("use "):
            return Text(line, style=design.MUTED)
        return Text(line, style=design.TEXT)
    t = Text(line)
    if "\tConnect\t" in line or "\tQuit\t" in line:
        t.stylize(design.MUTED)
    elif "\tQuery\t" in line:
        i = line.index("\tQuery\t")
        t.stylize(design.MUTED, 0, i + 7)
    return t


def level_ok(line: str, level: str) -> bool:
    if level == "all":
        return True
    if level == "errors":
        return "[ERROR]" in line
    return "[ERROR]" in line or "[Warning]" in line


class LogsPane(TabPane):
    def __init__(self) -> None:
        super().__init__("📜 Server logs", id="logs-pane")
        self.path = ""

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar"):
            yield Select(KINDS, value="error", allow_blank=False, compact=True, id="lg-kind")
            yield Button("↻ Refresh", id="lg-refresh", compact=True)
            yield Checkbox("Follow (live)", False, id="lg-follow", compact=True)
            yield Select([("Last 200 lines", 200), ("Last 1000 lines", 1000), ("Last 5000 lines", 5000)],
                         value=1000, allow_blank=False, compact=True, id="lg-lines")
            yield Select([("All lines", "all"), ("Warnings + errors", "warn"), ("Errors only", "errors")],
                         value="all", allow_blank=False, compact=True, id="lg-level")
            yield Input(placeholder="filter: text to look for", id="lg-filter", compact=True)
            yield Button("Show in Finder", id="lg-finder", compact=True)
        with Horizontal(classes="toolbar", id="lg-switch"):
            yield Static("", id="lg-state")
            yield Button("Turn on", id="lg-toggle", compact=True)
            yield Static(" record queries slower than ", id="lg-lqt-label")
            yield Input("", id="lg-lqt", compact=True, type="number")
            yield Static(" seconds ", id="lg-lqt-s")
            yield Button("Set", id="lg-lqt-set", compact=True)
        yield Static("", id="lg-about", classes="r-note")
        yield RichLog(id="lg-text", wrap=False, markup=False, highlight=False, max_lines=6000)

    def on_mount(self) -> None:
        self.set_interval(2, self.tick)
        self.kind_changed()

    @property
    def kind(self) -> str:
        return self.query_one("#lg-kind", Select).value

    # ---------- which file / on-off state ----------
    def log_settings(self) -> dict:
        _, r = db.query("SELECT @@log_error, @@datadir, @@slow_query_log, @@slow_query_log_file, @@long_query_time, "
                        "@@general_log, @@general_log_file, @@log_output")
        log_err, datadir, slow_on, slow_file, lqt, gen_on, gen_file, output = r[0]
        if not log_err.startswith("/"):
            log_err = os.path.join(datadir, log_err.removeprefix("./"))
        fix = lambda f: f if f.startswith("/") else os.path.join(datadir, f)  # noqa: E731
        return dict(error=log_err, slow=fix(slow_file), general=fix(gen_file), slow_on=bool(slow_on),
                    general_on=bool(gen_on), lqt=float(lqt), output=output)

    @on(Select.Changed, "#lg-kind")
    def kind_changed(self) -> None:
        k = self.kind
        self.query_one("#lg-level").display = k == "error"
        self.query_one("#lg-about", Static).update(Text(" " + ABOUT[k], style=design.MUTED))
        self.query_one("#lg-switch").display = k != "error"
        for w in ("#lg-lqt-label", "#lg-lqt", "#lg-lqt-s", "#lg-lqt-set"):
            self.query_one(w).display = k == "slow"
        try:
            s = self.log_settings()
        except Exception as e:
            p = db.ACTIVE["mgmt"].get("error_log") or ""
            if k == "error" and p:
                self.path = p
                self.reload()
            else:
                self.show_error(f"The server isn't answering, so its log settings can't be read: {err_text(e)}")
            return
        self.path = db.ACTIVE["mgmt"].get("error_log") or s["error"] if k == "error" else s[k]
        if k != "error":
            on_ = s[f"{k}_on"]
            state = Text.assemble(("● ON " if on_ else "○ OFF ", "bold " + design.MINT if on_ else "bold " + design.MUTED),
                                  (f" {os.path.basename(self.path)}", design.MUTED))
            if "FILE" not in s["output"]:
                state.append(f"  ⚠ log_output is {s['output']}, so nothing goes to the file", style=design.YELLOW)
            self.query_one("#lg-state", Static).update(state)
            self.query_one("#lg-toggle", Button).label = "Turn off" if on_ else "Turn on"
            if k == "slow" and not self.query_one("#lg-lqt", Input).value:
                self.query_one("#lg-lqt", Input).value = f"{s['lqt']:g}"
        self.reload()

    # ---------- reading ----------
    def read_tail(self, n: int) -> str:
        from conn_ui import read_remote_or_local
        return read_remote_or_local(db.ACTIVE, self.path, tail=n)

    def show_error(self, msg: str) -> None:
        log = self.query_one("#lg-text", RichLog)
        log.clear()
        log.write(Text(msg, style=design.RED))

    @on(Button.Pressed, "#lg-refresh")
    @on(Select.Changed, "#lg-lines")
    @on(Select.Changed, "#lg-level")
    @on(Input.Submitted, "#lg-filter")
    @on(Input.Changed, "#lg-filter")
    def reload(self) -> None:
        if not self.path:
            return
        try:
            text = self.read_tail(self.query_one("#lg-lines", Select).value)
        except FileNotFoundError:
            self.show_error(f"{self.path} doesn't exist yet" + (" — turn the log on and run some queries."
                                                               if self.kind != "error" else "."))
            return
        except OSError as e:
            self.show_error(f"Can't read {self.path}: {e}")
            return
        self.show_lines(text.splitlines())

    def show_lines(self, lines: list[str]) -> None:
        log = self.query_one("#lg-text", RichLog)
        log.clear()
        needle = self.query_one("#lg-filter", Input).value.strip().lower()
        level = self.query_one("#lg-level", Select).value if self.kind == "error" else "all"
        shown = 0
        for ln in lines:
            if needle and needle not in ln.lower():
                continue
            if not level_ok(ln, level):
                continue
            t = colour(ln, self.kind)
            if needle:
                t.highlight_words([needle], style="reverse", case_sensitive=False)
            log.write(t)
            shown += 1
        if not shown:
            log.write(Text("(nothing to show" + (" for this filter)" if needle or level != "all" else " yet)"),
                           style=design.MUTED))
        self.query_one("#lg-about", Static).update(Text(
            f" {ABOUT[self.kind]}   ·   {shown} line(s) · {time.strftime('%H:%M:%S')}", style=design.MUTED))
        log.scroll_end(animate=False)

    def tick(self) -> None:
        if self.query_one("#lg-follow", Checkbox).value and self.is_attached and self.display:
            self.reload()

    # ---------- switching logs on/off ----------
    @on(Button.Pressed, "#lg-toggle")
    def toggle(self) -> None:
        k = self.kind
        var = "slow_query_log" if k == "slow" else "general_log"
        try:
            on_ = bool(db.query(f"SELECT @@{var}")[1][0][0])
            if not on_ and "FILE" not in db.query("SELECT @@log_output")[1][0][0]:
                db.execute("SET GLOBAL log_output = 'FILE'")
            db.execute(f"SET GLOBAL {var} = {'OFF' if on_ else 'ON'}")
        except Exception as e:
            self.app.notify(f"Couldn't change {var}: {err_text(e)}", severity="error", timeout=10)
            return
        self.app.notify(f"{'Turned off' if on_ else 'Turned on'} the {k} log "
                        "(until MySQL restarts — put it in my.cnf to keep it)")
        if not on_:
            self.query_one("#lg-follow", Checkbox).value = True
        self.kind_changed()

    @on(Button.Pressed, "#lg-lqt-set")
    @on(Input.Submitted, "#lg-lqt")
    def set_lqt(self) -> None:
        try:
            v = float(self.query_one("#lg-lqt", Input).value)
            db.execute("SET GLOBAL long_query_time = %s", (v,))
        except Exception as e:
            self.app.notify(f"Couldn't set the limit: {err_text(e)}", severity="error")
            return
        self.app.notify(f"Slow log now records queries slower than {v:g} s (new connections use it).")

    @on(Button.Pressed, "#lg-finder")
    def reveal(self) -> None:
        if db.ACTIVE["method"] == "ssh":
            self.app.notify("This log is on the remote server.", severity="warning")
            return
        if self.path and os.path.exists(self.path):
            subprocess.run(["open", "-R", self.path])
        else:
            self.app.notify("The file doesn't exist yet.", severity="warning")
