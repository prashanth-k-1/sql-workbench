"""Backup & restore pane (like Workbench's Data Export / Data Import)."""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (Button, Checkbox, Input, Label, OptionList, RichLog, Select, SelectionList, Static,
                             TabPane)
from textual.widgets.option_list import Option

import db

SYSTEM_DBS = {"mysql", "information_schema", "performance_schema", "sys"}
BACKUP_DIR = Path.home() / "sql" / "backups"


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def dump_args(what: str, routines: bool, events: bool, triggers: bool, create_db: bool) -> list[str]:
    a = ["--single-transaction", "--set-gtid-purged=OFF", "--no-tablespaces", "--default-character-set=utf8mb4",
         "--hex-blob"]
    if what == "structure":
        a.append("--no-data")
    elif what == "data":
        a += ["--no-create-info", "--skip-triggers"]
        triggers = False
    if routines:
        a.append("--routines")
    if events:
        a.append("--events")
    if not triggers and "--skip-triggers" not in a:
        a.append("--skip-triggers")
    if not create_db:
        a.append("--no-create-db")
    return a


def guess_db(path: str) -> str:
    """'shop-2026-12-09_1530.sql' -> 'shop'."""
    stem = Path(path).stem
    return re.sub(r"[-_]\d{4}-\d{2}-\d{2}.*$", "", stem) or stem


class BackupPane(TabPane):
    def __init__(self, preselect: str | None = None, start_on: str = "export") -> None:
        super().__init__("⤓ Backup & restore", id=f"backup-{time.time_ns()}")
        self.preselect, self.start_on = preselect, start_on
        self.busy = False

    def compose(self) -> ComposeResult:
        dbs = self.dbs = [d for d in db.databases() if d not in SYSTEM_DBS]
        with Horizontal(classes="bk-cols"):
            with VerticalScroll(classes="bk-col", id="bk-export"):
                yield Static("[b]⤓ Backup (export to .sql)[/b]", classes="bk-head")
                yield Static("Saves databases as SQL files you can keep, share, or restore later.", classes="hint")
                yield Label("Databases")
                yield SelectionList(*[(d, d, d == self.preselect) for d in dbs], id="bk-dbs")
                yield Label("What to save")
                yield Select([("Structure and data", "all"), ("Structure only (empty tables)", "structure"),
                              ("Data only (INSERTs)", "data")], value="all", allow_blank=False, id="bk-what")
                yield Checkbox("Stored procedures & functions", True, id="bk-routines")
                yield Checkbox("Events", True, id="bk-events")
                yield Checkbox("Triggers", True, id="bk-triggers")
                yield Checkbox("Include CREATE DATABASE + USE (restores into the same name)", False, id="bk-createdb")
                yield Label("Save to folder")
                with Horizontal(classes="bk-row"):
                    yield Input(str(BACKUP_DIR), id="bk-folder")
                    yield Button("Choose…", id="bk-pickfolder", compact=True)
                yield Static("", id="bk-files", classes="hint")
                yield Button("⤓ Start backup", id="bk-go", variant="primary")
            with VerticalScroll(classes="bk-col", id="bk-import"):
                yield Static("[b]⤒ Restore (import a .sql file)[/b]", classes="bk-head")
                yield Static("Runs a .sql backup on a database. Tables in the file replace tables with the "
                             "same name; other tables are left alone.", classes="hint")
                yield Label("Backup file")
                with Horizontal(classes="bk-row"):
                    yield Input(placeholder="/path/to/backup.sql", id="rs-file")
                    yield Button("Choose…", id="rs-pickfile", compact=True)
                yield Label("Recent backups (click one)")
                yield OptionList(id="rs-recent")
                yield Label("Restore into")
                yield Select([(d, d) for d in dbs] + [("＋ A new database…", "__new__")],
                             prompt="pick a database", id="rs-target")
                yield Input(placeholder="new database name", id="rs-newname", restrict=r"[A-Za-z0-9_]*")
                yield Checkbox("Keep going after an error (skip bad statements)", False, id="rs-force")
                yield Button("⤒ Start restore", id="rs-go", variant="warning")
        yield Static("", id="bk-progress")
        yield RichLog(id="bk-log", wrap=True, markup=False, highlight=False)

    def on_mount(self) -> None:
        self.query_one("#rs-newname").display = False
        self.load_recent()
        self.update_files()
        if self.start_on == "import" and self.preselect:
            self.query_one("#rs-target", Select).value = self.preselect
            self.query_one("#rs-file").focus()

    def say(self, msg, style: str = "") -> None:
        self.query_one("#bk-log", RichLog).write(Text(msg, style=style) if isinstance(msg, str) else msg)

    def progress(self, msg: str, style: str = "yellow") -> None:
        self.query_one("#bk-progress", Static).update(Text(msg, style=style))

    # ---------- export ----------
    @on(SelectionList.SelectedChanged, "#bk-dbs")
    @on(Input.Changed, "#bk-folder")
    def update_files(self) -> None:
        chosen = self.query_one("#bk-dbs", SelectionList).selected
        stamp = time.strftime("%Y-%m-%d_%H%M")
        names = ", ".join(f"{d}-{stamp}.sql" for d in chosen[:3]) + (" …" if len(chosen) > 3 else "")
        self.query_one("#bk-files", Static).update(f"Will create: {names}" if chosen else "Tick at least one database.")

    @on(Button.Pressed, "#bk-pickfolder")
    def pick_folder(self) -> None:
        self.app.finder("folder", lambda p: setattr(self.query_one("#bk-folder", Input), "value", p.rstrip("/")),
                        "Where should backups go?")

    @on(Button.Pressed, "#bk-go")
    def start_backup(self) -> None:
        if self.busy:
            return
        dbs = list(self.query_one("#bk-dbs", SelectionList).selected)
        if not dbs:
            self.progress("Tick at least one database to back up.", "red")
            return
        folder = Path(os.path.expanduser(self.query_one("#bk-folder", Input).value.strip() or str(BACKUP_DIR)))
        args = dump_args(self.query_one("#bk-what", Select).value,
                         self.query_one("#bk-routines", Checkbox).value,
                         self.query_one("#bk-events", Checkbox).value,
                         self.query_one("#bk-triggers", Checkbox).value,
                         self.query_one("#bk-createdb", Checkbox).value)
        self.busy = True
        self.backup_worker(dbs, folder, args)

    @work(thread=True, exclusive=True, group="backup")
    def backup_worker(self, dbs: list[str], folder: Path, args: list[str]) -> None:
        call = self.app.call_from_thread
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            call(self.progress, f"Can't create {folder}: {e}", "red")
            self.busy = False
            return
        stamp = time.strftime("%Y-%m-%d_%H%M")
        ok_files = []
        for d in dbs:
            path = folder / f"{d}-{stamp}.sql"
            argv, tmp = db.cli("mysqldump")
            if "--no-create-db" in args:
                cmd = argv + [a for a in args if a != "--no-create-db"] + [d]
            else:
                cmd = argv + args + ["--databases", d]
            shown = "mysqldump " + " ".join(args).replace("--no-create-db", "").strip() + f" {d} > {path.name}"
            call(self.say, f"$ {shown}", "dim")
            t0 = time.time()
            try:
                with open(path, "w") as f:
                    p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.PIPE, text=True)
                    while p.poll() is None:
                        time.sleep(0.25)
                        call(self.progress, f"⏳ Backing up {d}… {human(path.stat().st_size)} written")
                    err = p.stderr.read()
            finally:
                os.unlink(tmp)
            err = "\n".join(ln for ln in err.splitlines() if "Using a password" not in ln)
            if p.returncode:
                call(self.say, f"✗ {d}: {err.strip()[:400]}", "bold red")
                path.unlink(missing_ok=True)
            else:
                size = path.stat().st_size
                call(self.say, f"✓ {d} → {path.name}  ({human(size)}, {time.time() - t0:.1f}s) in {path.parent}", "green")
                if err.strip():
                    call(self.say, "  ⚠ " + err.strip()[:300], "yellow")
                ok_files.append(path)
        call(self.progress, f"✓ Backup finished: {len(ok_files)} of {len(dbs)} database(s) saved.",
             "bold green" if len(ok_files) == len(dbs) else "bold red")
        call(self.load_recent)
        self.busy = False

    # ---------- import ----------
    def load_recent(self) -> None:
        ol = self.query_one("#rs-recent", OptionList)
        ol.clear_options()
        folder = Path(os.path.expanduser(self.query_one("#bk-folder", Input).value.strip() or str(BACKUP_DIR)))
        files = sorted(folder.glob("*.sql"), key=lambda p: p.stat().st_mtime, reverse=True)[:15] \
            if folder.is_dir() else []
        if not files:
            ol.add_option(Option(Text("(no backups in this folder yet)", style="dim"), disabled=True))
        for f in files:
            when = time.strftime("%d %b %H:%M", time.localtime(f.stat().st_mtime))
            ol.add_option(Option(f"{f.name}   [dim]{human(f.stat().st_size)} · {when}[/dim]", id=str(f)))

    @on(OptionList.OptionSelected, "#rs-recent")
    def recent_picked(self, e: OptionList.OptionSelected) -> None:
        if e.option.id:
            self.set_file(e.option.id)

    @on(Button.Pressed, "#rs-pickfile")
    def pick_file(self) -> None:
        self.app.finder("file", self.set_file, "Choose a .sql backup to restore")

    def set_file(self, path: str) -> None:
        self.query_one("#rs-file", Input).value = path
        tgt = self.query_one("#rs-target", Select)
        if tgt.is_blank():
            guess = guess_db(path)
            if guess in self.dbs:
                tgt.value = guess
            else:
                tgt.value = "__new__"
                self.query_one("#rs-newname", Input).value = guess

    @on(Select.Changed, "#rs-target")
    def target_changed(self, e: Select.Changed) -> None:
        self.query_one("#rs-newname").display = e.value == "__new__"

    @on(Button.Pressed, "#rs-go")
    def start_restore(self) -> None:
        from workbench import ConfirmScreen
        if self.busy:
            return
        path = os.path.expanduser(self.query_one("#rs-file", Input).value.strip())
        if not path or not os.path.isfile(path):
            self.progress("Choose a .sql file that exists.", "red")
            return
        tv = self.query_one("#rs-target", Select).value
        new = tv == "__new__"
        target = self.query_one("#rs-newname", Input).value.strip() if new else tv
        if not target or target == Select.BLANK:
            self.progress("Choose which database to restore into.", "red")
            return
        if new and target in db.databases():
            self.progress(f"A database called {target} already exists — pick it in the list instead.", "red")
            return
        force = self.query_one("#rs-force", Checkbox).value
        with open(path, errors="replace") as f:
            head = f.read(200_000)
        if re.search(r"^\s*USE\s+`", head, re.M | re.I):
            note = ("\n\n⚠ This file has its own CREATE DATABASE / USE line, so its tables may go into the "
                    "database named inside the file instead.")
        else:
            note = ""
        tables = 0 if new else len(db.tables(target))
        msg = (f"File: {path}\nInto: {target}" + (" (will be created)" if new else f" ({tables} table(s) now)") +
               "\n\nTables in the backup replace tables with the same name." + note)

        def go(yes):
            if yes:
                self.busy = True
                self.restore_worker(path, target, new, force)
        self.app.push_screen(ConfirmScreen(f"Restore into {target}?", msg, "Restore", danger=not new), go)

    @work(thread=True, exclusive=True, group="backup")
    def restore_worker(self, path: str, target: str, new: bool, force: bool) -> None:
        call = self.app.call_from_thread
        if new:
            try:
                db.execute(f"CREATE DATABASE {db.q(target)}")
                call(self.say, f"✓ CREATE DATABASE {target}", "green")
            except Exception as e:
                call(self.say, f"✗ {e}", "bold red")
                self.busy = False
                return
        argv, tmp = db.cli("mysql")
        cmd = argv + (["--force"] if force else []) + ["--default-character-set=utf8mb4", target]
        call(self.say, f"$ mysql {'--force ' if force else ''}{target} < {Path(path).name}", "dim")
        total = os.path.getsize(path) or 1
        sent, t0 = 0, time.time()
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            last = 0.0
            with open(path, "rb") as f:
                try:
                    while chunk := f.read(256 * 1024):
                        p.stdin.write(chunk)
                        sent += len(chunk)
                        if time.time() - last > 0.25:
                            last = time.time()
                            call(self.progress, f"⏳ Restoring {Path(path).name} → {target}… "
                                                f"{sent * 100 // total}% ({human(sent)} of {human(total)})")
                except BrokenPipeError:
                    pass  # mysql stopped early because of an error; read it below
            try:
                p.stdin.close()
            except BrokenPipeError:
                pass
            err = p.stderr.read()
            p.wait()
        finally:
            os.unlink(tmp)
        err = "\n".join(ln for ln in err.decode(errors="replace").splitlines() if "Using a password" not in ln)
        if p.returncode and not force:
            call(self.say, f"✗ Stopped: {err.strip()[:500]}", "bold red")
            call(self.progress, "✗ Restore stopped at the first error (tick 'Keep going' to skip errors).", "bold red")
        else:
            if err.strip():
                call(self.say, "⚠ Problems (skipped):\n" + err.strip()[:1500], "yellow")
            n = len(db.tables(target))
            call(self.say, f"✓ Restored into {target}: now {n} table(s) ({time.time() - t0:.1f}s)", "green")
            call(self.progress, f"✓ Restore finished into {target}.", "bold green")
        call(self.refresh_targets, target)
        call(self.app.refresh_db_tree)
        self.busy = False

    def refresh_targets(self, keep: str | None = None) -> None:
        self.dbs = [d for d in db.databases() if d not in SYSTEM_DBS]
        sel = self.query_one("#rs-target", Select)
        sel.set_options([(d, d) for d in self.dbs] + [("＋ A new database…", "__new__")])
        if keep in self.dbs:
            sel.value = keep
        bl = self.query_one("#bk-dbs", SelectionList)
        chosen = set(bl.selected)
        bl.clear_options()
        bl.add_options([(d, d, d in chosen) for d in self.dbs])
