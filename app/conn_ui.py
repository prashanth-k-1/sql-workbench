"""Connections manager (like MySQL Workbench's "Setup New Connection" / "Manage Server
Connections") plus the server-management helpers (start / stop / config / log)."""

from __future__ import annotations

import copy
import os
import shlex
import subprocess

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (Button, Checkbox, Input, Label, OptionList, Select, Static,
                             TabbedContent, TabPane, TextArea)
from textual.widgets.option_list import Option

import connections as cx
import engines

from paths import BREW
MGMT_KINDS = [("Homebrew service on this Mac (brew services)", "homebrew"),
              ("My own commands", "custom"),
              ("Don't manage the server", "none")]
HOMEBREW = dict(start="brew services start mysql", stop="brew services stop mysql",
                restart="brew services restart mysql", config_file=str(BREW / "etc/my.cnf"))


def field(label: str, widget, hint: str = "") -> Vertical:
    kids = [Label(label), widget] + ([Static(hint, classes="hint")] if hint else [])
    return Vertical(*kids, classes="cf")


class ConnectionsScreen(ModalScreen[dict | None]):
    """Returns {"profile": p, "password": pw} when the user presses Connect."""

    BINDINGS = [Binding("escape", "close_screen", "Close")]

    def __init__(self, active_id: str) -> None:
        super().__init__()
        self.data = cx.load()
        if not self.data["profiles"]:          # everything was deleted: start with a fresh form
            p = cx.new_profile(cx.default_profile()["name"])
            self.data["profiles"].append(p)
            self.data["default"] = p["id"]
        self.cur_id = active_id if cx.find(self.data, active_id) else self.data["default"]
        self.typed_pw: dict[str, str] = {}   # passwords typed but not stored
        self.filling = False

    # ---------------- layout ----------------
    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog conns"):
            yield Static("[b]Connections[/b]   [dim]MySQL · PostgreSQL · SQL Server · SQLite — changes save by "
                         "themselves · Esc closes[/dim]")
            with Horizontal(id="c-body"):
                with Vertical(id="c-side"):
                    yield OptionList(id="c-list")
                    with Horizontal(classes="buttons left"):
                        yield Button("＋ New", id="c-new", compact=True)
                        yield Button("⧉ Copy", id="c-dup", compact=True)
                        yield Button("✕", id="c-del", compact=True, variant="error", tooltip="Delete connection")
                    yield Button("★ Make default", id="c-default", compact=True)
                with Vertical(id="c-form"):
                    with Horizontal(classes="row"):
                        yield field("Connection Name", Input(id="c-name"))
                        yield field("Connection Method", Select([(v, k) for k, v in cx.METHODS.items()],
                                                                allow_blank=False, id="c-method"))
                    with Horizontal(classes="row"):
                        yield field("Database type", Select([(f"{engines.ICONS[k]} {v}", k)
                                                             for k, v in engines.ENGINES.items()],
                                                            allow_blank=False, id="c-engine"))
                        yield field("Description", Input(placeholder="a short note shown on the Home tile",
                                                         id="c-description"))
                    with Horizontal(classes="row sqlite-only"):
                        yield field("SQLite database file", Input(placeholder="~/data/shop.db", id="c-file"))
                        with Vertical(classes="cf"):
                            yield Label(" ")
                            yield Button("Choose file…", id="c-pickfile", compact=True)
                            yield Checkbox("Create it if missing", id="c-create_file", compact=True)
                    with TabbedContent(id="c-tabs"):
                        with TabPane("Parameters", id="tab-params"):
                            with VerticalScroll():
                                with Horizontal(classes="row ssh-only"):
                                    yield field("SSH Hostname", Input(placeholder="server.example.com", id="c-ssh_host"))
                                    yield field("SSH Port", Input(type="integer", id="c-ssh_port"))
                                with Horizontal(classes="row ssh-only"):
                                    yield field("SSH Username", Input(id="c-ssh_user"))
                                    yield field("SSH Key File", Input(placeholder="~/.ssh/id_ed25519 (empty = ssh default)",
                                                                      id="c-ssh_key"))
                                with Horizontal(classes="row tcp-only"):
                                    yield field("Hostname", Input(id="c-host"))
                                    yield field("Port", Input(type="integer", id="c-port"))
                                yield Static("Over SSH, Hostname/Port are MySQL as seen from the SSH server "
                                             "(usually 127.0.0.1 : 3306).", classes="hint ssh-only")
                                with Horizontal(classes="row sock-only"):
                                    yield field("Socket file", Input(id="c-socket"))
                                with Horizontal(classes="row"):
                                    yield field("Username", Input(id="c-user"))
                                    yield field("Default Schema", Input(placeholder="empty = none", id="c-schema"))
                                with Horizontal(classes="row"):
                                    yield field("Password", Input(password=True, id="c-pw"))
                                    with Vertical(classes="cf"):
                                        yield Label(" ")
                                        yield Checkbox("Store in Keychain", True, id="c-store", compact=True)
                                        yield Button("Clear stored password", id="c-clear", compact=True)
                                yield Static(id="c-pwnote", classes="hint")
                        with TabPane("SSL", id="tab-ssl"):
                            with VerticalScroll():
                                yield field("Use SSL", Select([(v, k) for k, v in cx.SSL_MODES.items()],
                                                              allow_blank=False, id="c-ssl_mode"))
                                yield field("SSL CA File", Input(placeholder="ca.pem (needed to verify the server)",
                                                                 id="c-ssl_ca"))
                                with Horizontal(classes="row"):
                                    yield field("SSL Cert File", Input(placeholder="client-cert.pem (optional)",
                                                                       id="c-ssl_cert"))
                                    yield field("SSL Key File", Input(placeholder="client-key.pem (optional)",
                                                                      id="c-ssl_key"))
                                yield Static(
                                    "If available: encrypt when the server can (your local MySQL can).\n"
                                    "Require: refuse to connect without encryption.\n"
                                    "Verify CA: also check the server's certificate was signed by the CA file.\n"
                                    "Verify identity: also check the certificate matches the hostname.\n"
                                    "Socket connections never use SSL (they never leave your Mac).", classes="hint")
                        with TabPane("Advanced", id="tab-adv"):
                            with VerticalScroll():
                                with Horizontal(classes="checks"):
                                    yield Checkbox("Use compression protocol", id="c-compress", compact=True)
                                    yield Checkbox("Allow LOAD DATA LOCAL INFILE", id="c-local_infile", compact=True)
                                with Horizontal(classes="row"):
                                    yield field("Connect timeout (s)", Input(type="integer", id="c-connect_timeout"))
                                    yield field("Read timeout (s)", Input(type="integer", id="c-read_timeout"),
                                                "0 = wait forever")
                                    yield field("Character set", Input(id="c-charset"))
                                yield field("SQL_MODE", Input(placeholder="empty = server default", id="c-sql_mode"))
                                yield field("Others (SQL run after connecting)",
                                            Input(placeholder="e.g. SET time_zone='+05:30'", id="c-init_command"))
                        with TabPane("Server Management", id="tab-mgmt"):
                            with VerticalScroll():
                                yield field("How is this server run?",
                                            Select(MGMT_KINDS, allow_blank=False, id="c-mgmt_kind"))
                                with Horizontal(classes="row mg"):
                                    yield field("Start command", Input(id="c-mgmt_start"))
                                    yield field("Stop command", Input(id="c-mgmt_stop"))
                                with Horizontal(classes="row mg"):
                                    yield field("Restart command", Input(id="c-mgmt_restart"))
                                with Horizontal(classes="row mg"):
                                    yield field("Configuration file (my.cnf)", Input(id="c-mgmt_config_file"))
                                    yield field("Error log", Input(placeholder="empty = ask the server",
                                                                   id="c-mgmt_error_log"))
                                yield Static(id="c-mgmtnote", classes="hint")
                    yield Static(id="c-result", classes="status")
                    with Horizontal(classes="buttons"):
                        yield Button("Test Connection", id="c-test")
                        yield Button("Connect", id="c-connect", variant="primary")
                        yield Button("Close", id="c-close")

    def on_mount(self) -> None:
        self.fill_list()
        self.show_profile()

    # ---------------- list ----------------
    def fill_list(self) -> None:
        ol = self.query_one("#c-list", OptionList)
        ol.clear_options()
        for p in self.data["profiles"]:
            star = "★ " if p["id"] == self.data["default"] else "  "
            where = {"tcp": f"{p['host']}:{p['port']}", "socket": "socket",
                     "ssh": f"ssh {p['ssh_host'] or '?'}"}[p["method"]]
            ol.add_option(Option(Text.assemble(star, (p["name"], "bold"), "\n  ",
                                               (f"{p['user']} @ {where}", "dim")), id=p["id"]))
        idx = next(i for i, p in enumerate(self.data["profiles"]) if p["id"] == self.cur_id)
        ol.highlighted = idx

    @property
    def prof(self) -> dict:
        return cx.find(self.data, self.cur_id)

    @on(OptionList.OptionHighlighted, "#c-list")
    def picked(self, event: OptionList.OptionHighlighted) -> None:
        if self.filling or event.option.id == self.cur_id:
            return
        self.store_form()
        self.cur_id = event.option.id
        self.show_profile()

    # ---------------- form <-> profile ----------------
    SIMPLE = ["name", "description", "file", "host", "port", "socket", "user", "schema", "ssh_host", "ssh_port", "ssh_user",
              "ssh_key", "ssl_ca", "ssl_cert", "ssl_key", "connect_timeout", "read_timeout",
              "charset", "sql_mode", "init_command"]
    INTS = {"port", "ssh_port", "connect_timeout", "read_timeout"}

    def show_profile(self) -> None:
        p = self.prof
        self.filling = True
        try:
            for k in self.SIMPLE:
                self.query_one(f"#c-{k}", Input).value = str(p.get(k, "") or ("0" if k == "read_timeout" else ""))
            self.query_one("#c-engine", Select).value = p.get("engine") or "mysql"
            self.query_one("#c-create_file", Checkbox).value = bool(p.get("create_file"))
            self.query_one("#c-method", Select).value = p["method"]
            self.query_one("#c-ssl_mode", Select).value = p["ssl_mode"]
            self.query_one("#c-compress", Checkbox).value = bool(p["compress"])
            self.query_one("#c-local_infile", Checkbox).value = bool(p["local_infile"])
            m = p["mgmt"]
            self.query_one("#c-mgmt_kind", Select).value = m["kind"]
            for k in ("start", "stop", "restart", "config_file", "error_log"):
                self.query_one(f"#c-mgmt_{k}", Input).value = m.get(k, "")
            self.query_one("#c-pw", Input).value = self.typed_pw.get(p["id"], "")
            self.query_one("#c-result", Static).update("")
        finally:
            self.filling = False
        self.update_visibility()
        self.update_pw_note()

    def store_form(self) -> None:
        """Copy the form into the current profile and save connections.json."""
        p = self.prof
        if p is None:
            return
        for k in self.SIMPLE:
            v = self.query_one(f"#c-{k}", Input).value.strip()
            if k in self.INTS:
                try:
                    v = int(v or 0)
                except ValueError:
                    v = p.get(k, 0)
            p[k] = v
        p["name"] = p["name"] or "Unnamed"
        p["engine"] = self.query_one("#c-engine", Select).value
        p["create_file"] = self.query_one("#c-create_file", Checkbox).value
        p["method"] = self.query_one("#c-method", Select).value
        p["ssl_mode"] = self.query_one("#c-ssl_mode", Select).value
        p["compress"] = self.query_one("#c-compress", Checkbox).value
        p["local_infile"] = self.query_one("#c-local_infile", Checkbox).value
        m = p["mgmt"]
        m["kind"] = self.query_one("#c-mgmt_kind", Select).value
        for k in ("start", "stop", "restart", "config_file", "error_log"):
            m[k] = self.query_one(f"#c-mgmt_{k}", Input).value.strip()
        pw = self.query_one("#c-pw", Input).value
        if pw:
            if self.query_one("#c-store", Checkbox).value:
                try:
                    cx.set_password(p["id"], pw)
                    self.typed_pw.pop(p["id"], None)
                    self.query_one("#c-pw", Input).value = ""
                except Exception as e:
                    self.query_one("#c-result", Static).update(Text(f"Keychain refused: {e}", style="red"))
                    self.typed_pw[p["id"]] = pw
            else:
                self.typed_pw[p["id"]] = pw
        cx.save(self.data)
        self.update_pw_note()

    def update_pw_note(self) -> None:
        p = self.prof
        stored = cx.get_password(p["id"]) is not None
        typed = p["id"] in self.typed_pw
        if stored:
            note = "🔑 A password is stored in the macOS Keychain. Type a new one to replace it."
        elif typed:
            note = "Password kept for this session only (not stored)."
        elif p["user"] == "root" and cx.is_local(p) and os.path.exists(cx.MY_CNF):
            note = "No password here: root's password from ~/.my.cnf is used."
        else:
            note = "No password stored. Leave empty if the user has none."
        self.query_one("#c-pwnote", Static).update(note)
        self.query_one("#c-clear", Button).display = stored

    def update_visibility(self) -> None:
        eng = self.query_one("#c-engine", Select).value
        sqlite = eng == "sqlite"
        for w in self.query(".sqlite-only"):
            w.display = sqlite
        self.query_one("#c-tabs", TabbedContent).display = not sqlite
        self.query_one("#c-method", Select).parent.display = not sqlite
        for tab in ("tab-mgmt", "tab-adv"):
            try:
                self.query_one("#c-tabs", TabbedContent).show_tab(tab) if eng == "mysql" else \
                    self.query_one("#c-tabs", TabbedContent).hide_tab(tab)
            except Exception:
                pass
        try:
            self.query_one("#c-schema", Input).parent.query_one(Label).update(
                "Default Schema" if eng == "mysql" else "Database")
        except Exception:
            pass
        method = self.query_one("#c-method", Select).value
        for w in self.query(".ssh-only"):
            w.display = method == "ssh"
        for w in self.query(".tcp-only"):
            w.display = method in ("tcp", "ssh")
        for w in self.query(".sock-only"):
            w.display = method == "socket"
        kind = self.query_one("#c-mgmt_kind", Select).value
        for w in self.query(".mg"):
            w.display = kind != "none"
        for k in ("start", "stop", "restart", "config_file"):
            self.query_one(f"#c-mgmt_{k}", Input).disabled = kind == "homebrew"
        where = "on the SSH server" if method == "ssh" else "on this Mac"
        notes = {"homebrew": "Uses Homebrew's own commands. The ⚙ Server page gets Start / Stop / Restart, "
                             "Options file and Error log buttons.",
                 "custom": f"Your commands run {where} when you press Start / Stop / Restart on the ⚙ Server page.",
                 "none": "No Start / Stop buttons (for example a hosted database you don't run yourself)."}
        self.query_one("#c-mgmtnote", Static).update(notes[kind])

    @on(Select.Changed, "#c-engine")
    def engine_changed(self, event: Select.Changed) -> None:
        if self.filling:
            return
        eng = event.value
        port = self.query_one("#c-port", Input)
        if port.value.strip() in ("", *(str(x) for x in engines.PORTS.values())):
            port.value = str(engines.PORTS[eng] or "")
        user = self.query_one("#c-user", Input)
        if user.value.strip() in ("", "root", "postgres", "sa"):
            user.value = {"mysql": "root", "postgres": "postgres", "mssql": "sa"}.get(eng, "")
        schema = self.query_one("#c-schema", Input)
        if schema.value.strip() in ("", "practice", "postgres", "master"):
            schema.value = {"mysql": "practice", "postgres": "postgres", "mssql": "master"}.get(eng, "")
        if eng != "mysql" and self.query_one("#c-method", Select).value == "socket" and eng != "postgres":
            self.query_one("#c-method", Select).value = "tcp"
        if eng != "mysql":
            self.query_one("#c-mgmt_kind", Select).value = "none"
        self.update_visibility()
        self.store_form()

    @on(Button.Pressed, "#c-pickfile")
    def pick_file(self) -> None:
        def chosen(path: str) -> None:
            self.query_one("#c-file", Input).value = path
            if not self.query_one("#c-name", Input).value.strip() or \
                    self.query_one("#c-name", Input).value.startswith("New connection"):
                self.query_one("#c-name", Input).value = os.path.basename(path)
            self.store_form()
        self.app.finder("file", chosen, "Choose a SQLite database file")

    @on(Select.Changed, "#c-method")
    @on(Select.Changed, "#c-mgmt_kind")
    def select_changed(self, event: Select.Changed) -> None:
        if self.filling:
            return
        if event.select.id == "c-mgmt_kind" and event.value == "homebrew":
            for k, v in HOMEBREW.items():
                self.query_one(f"#c-mgmt_{k}", Input).value = v
        if event.select.id == "c-method" and event.value == "ssh" and self.query_one("#c-mgmt_kind", Select).value == "homebrew":
            self.query_one("#c-mgmt_kind", Select).value = "custom"
        self.update_visibility()

    # ---------------- buttons ----------------
    @on(Button.Pressed, "#c-new")
    def add_new(self) -> None:
        self.store_form()
        p = cx.new_profile()
        self.data["profiles"].append(p)
        self.cur_id = p["id"]
        cx.save(self.data)
        self.fill_list()
        self.show_profile()
        self.query_one("#c-name", Input).focus()

    @on(Button.Pressed, "#c-dup")
    def duplicate(self) -> None:
        self.store_form()
        p = copy.deepcopy(self.prof)
        p["id"] = cx.new_profile()["id"]
        p["name"] += " (copy)"
        self.data["profiles"].append(p)
        self.cur_id = p["id"]
        cx.save(self.data)
        self.fill_list()
        self.show_profile()

    @on(Button.Pressed, "#c-del")
    def delete_profile(self) -> None:
        p = self.prof
        cx.clear_password(p["id"])
        self.data["profiles"].remove(p)
        if not self.data["profiles"]:
            self.data["default"] = ""
            cx.save(self.data)
            self.app.notify("Every connection is deleted. Add one with ＋ on Home (⌥G).")
            self.dismiss(None)
            return
        if self.data["default"] == p["id"]:
            self.data["default"] = self.data["profiles"][0]["id"]
        self.cur_id = self.data["profiles"][0]["id"]
        cx.save(self.data)
        self.fill_list()
        self.show_profile()

    @on(Button.Pressed, "#c-default")
    def make_default(self) -> None:
        self.store_form()
        self.data["default"] = self.cur_id
        cx.save(self.data)
        self.fill_list()
        self.query_one("#c-result", Static).update(f"★ {self.prof['name']} opens when you start `sql`.")

    @on(Button.Pressed, "#c-clear")
    def clear_pw(self) -> None:
        cx.clear_password(self.cur_id)
        self.update_pw_note()

    @on(Input.Changed, "#c-name")
    def renamed(self) -> None:
        if not self.filling:
            self.prof["name"] = self.query_one("#c-name", Input).value.strip() or "Unnamed"

    def session_pw(self) -> str | None:
        """Password to use right now: typed in the box, else stored/None."""
        typed = self.query_one("#c-pw", Input).value
        return typed or self.typed_pw.get(self.cur_id)

    @on(Button.Pressed, "#c-test")
    def start_test(self) -> None:
        pw = self.session_pw()
        self.store_form()
        self.query_one("#c-result", Static).update(Text("Connecting…", style="yellow"))
        self.run_test(copy.deepcopy(self.prof), pw)

    @work(thread=True, exclusive=True, group="conn-test")
    def run_test(self, p: dict, pw: str | None) -> None:
        ok, msg = cx.test(p, pw)
        self.app.call_from_thread(self.query_one("#c-result", Static).update,
                                  Text(msg, style="green" if ok else "red"))

    @on(Button.Pressed, "#c-connect")
    def connect_now(self) -> None:
        pw = self.session_pw()
        self.store_form()
        self.dismiss({"profile": self.prof, "password": pw})

    @on(Button.Pressed, "#c-close")
    def action_close_screen(self) -> None:
        self.store_form()
        self.dismiss(None)


# =====================================================================
#  Server management (Start / Stop / Restart, options file, error log)
# =====================================================================

def mgmt_run(p: dict, which: str) -> tuple[bool, str]:
    m = p["mgmt"]
    cmd = m.get(which, "").strip()
    if m["kind"] == "none" or not cmd:
        return False, f"No {which} command set (Connections → Server Management)."
    if p["method"] == "ssh":
        argv = ["ssh", "-o", "BatchMode=yes", "-p", str(p.get("ssh_port") or 22)]
        if p.get("ssh_key"):
            argv += ["-i", os.path.expanduser(p["ssh_key"])]
        argv += [f"{p['ssh_user']}@{p['ssh_host']}", cmd]
    else:
        argv = ["/bin/zsh", "-lc", cmd]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return False, f"`{cmd}` took over 90 seconds."
    out = (r.stdout + r.stderr).strip()
    return r.returncode == 0, f"$ {cmd}\n{out}"


def read_remote_or_local(p: dict, path: str, tail: int | None = None) -> str:
    path = os.path.expanduser(path)
    if p["method"] == "ssh":
        cmd = f"tail -n {tail} {shlex.quote(path)}" if tail else f"cat {shlex.quote(path)}"
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-p", str(p.get("ssh_port") or 22),
                            *(["-i", os.path.expanduser(p["ssh_key"])] if p.get("ssh_key") else []),
                            f"{p['ssh_user']}@{p['ssh_host']}", cmd], capture_output=True, text=True, timeout=30)
        if r.returncode:
            raise OSError(r.stderr.strip() or "could not read the file over SSH")
        return r.stdout
    with open(path, errors="replace") as f:
        lines = f.readlines()
    return "".join(lines[-tail:] if tail else lines)


class FileScreen(ModalScreen[str | None]):
    """Show a text file; editable ones return the new text on Save."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]

    def __init__(self, title: str, text: str, editable: bool, note: str = "") -> None:
        super().__init__()
        self.t, self.text, self.editable, self.note = title, text, editable, note

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog designer"):
            yield Static(f"[b]{self.t}[/b]")
            if self.note:
                yield Static(self.note, classes="hint")
            ta = TextArea.code_editor(self.text, language=None, theme="vscode_dark", id="f-text",
                                      read_only=not self.editable)
            yield ta
            with Horizontal(classes="buttons"):
                if self.editable:
                    yield Button("Save", id="f-save", variant="primary")
                yield Button("Close", id="f-close")

    def on_mount(self) -> None:
        ta = self.query_one("#f-text", TextArea)
        if not self.editable:
            ta.move_cursor((ta.document.line_count - 1, 0))
            ta.scroll_end(animate=False)

    @on(Button.Pressed, "#f-save")
    def save_file(self) -> None:
        self.dismiss(self.query_one("#f-text", TextArea).text)

    @on(Button.Pressed, "#f-close")
    def close_file(self) -> None:
        self.dismiss(None)
