"""Home screen: the connection tiles you see first, like MySQL Workbench's Home.

Click a tile (or Enter) to connect; the app opens on that connection."""

from __future__ import annotations

import os

import copy
import json
import time

from rich.text import Text
from textual import events, on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, ItemGrid, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widget import Widget
from textual.widgets import Button, Checkbox, Input, Label, Static

import connections as cx
import design


# Dark palette for Home (Workbench-style welcome page)
BG, PANEL, PANEL_HI, LINE = "#15161A", "#1F2127", "#272A33", "#343846"
TXT, MUTED, DIM = "#ECEAE6", "#9097A3", "#646B78"
ORANGE, BLUE, TEAL, LAV, GREEN, RED, YELLOW = ("#F28C28", "#5DA8F5", "#4CC4B3", "#A994F7",
                                               "#5BD48E", "#F26D6D", "#E8C15A")


def probe(p: dict) -> bool | None:
    """Is a server answering at this address? (No login — just 'is the door open'.) None = can't tell."""
    import socket
    if (p.get("engine") or "mysql") == "sqlite":
        import engines
        return os.path.exists(engines.sqlite_path(p))
    try:
        if p["method"] == "socket":
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(0.6)
            s.connect(p.get("socket") or "/tmp/mysql.sock")
        elif p["method"] == "ssh":
            return None
        else:
            s = socket.create_connection((p["host"], int(p["port"])), timeout=0.6)
        s.close()
        return True
    except OSError:
        return False


def where(p: dict) -> str:
    if p["method"] == "socket":
        return f"{p['user']} · socket {p.get('socket') or ''}"
    if p["method"] == "ssh":
        return f"{p['user']}@{p['host']}:{p['port']} via ssh {p['ssh_host'] or '?'}"
    return f"{p['user']}@{p['host']}:{p['port']}"


class Tile(Widget, can_focus=True):
    """One connection card."""

    def __init__(self, profile: dict, default: bool) -> None:
        super().__init__(id=f"tile-{profile['id']}", classes="tile")
        self.profile = profile
        self.default = default
        self.note: Text | None = None
        self.online: bool | None = None

    def render(self) -> Text:
        p = self.profile
        local = cx.is_local(p) and p["method"] != "ssh"
        t = Text(no_wrap=True, overflow="ellipsis")
        import engines as _e
        t.append(_e.ICONS[_e.engine(p)] + " ", style=BLUE)
        t.append(p["name"], style=f"bold {TXT}")
        if self.default:
            t.append("  ★ default", style=ORANGE)
        t.append("\n")
        import engines
        eng = engines.label(p)
        desc = p.get("description") or (f"{eng} server on this Mac" if local else f"Remote {eng} server")
        if engines.engine(p) == "sqlite":
            desc = p.get("description") or "SQLite database file"
        t.append(desc + "\n\n", style=MUTED)
        if engines.engine(p) == "sqlite":
            t.append("🪶 ", style=DIM)
            t.append(engines.sqlite_path(p) or "no file chosen", style=TXT)
            t.append("\n")
            t.append("⛁ ", style=DIM)
            t.append("SQLite", style=LAV)
        else:
            t.append("👤 ", style=DIM)
            t.append(p["user"], style=TEAL)
            t.append("   ⇄ ", style=DIM)
            t.append(where(p).split("@", 1)[-1] if p["method"] != "socket" else "local socket", style=TXT)
            t.append("\n")
            t.append("⛁ ", style=DIM)
            t.append((p.get("schema") or "no default database") + ("" if engines.is_mysql(p) else f" · {eng}"),
                     style=LAV)
        t.append("   ")
        sqlite = (p.get("engine") or "mysql") == "sqlite"
        if self.online is True:
            t.append("● file ready" if sqlite else "● online", style=GREEN)
        elif self.online is False:
            t.append("● file missing" if sqlite else "● offline", style=RED)
        elif p["method"] == "ssh":
            t.append("● via SSH", style=YELLOW)
        else:
            t.append("○ checking…", style=DIM)
        if self.note:
            t.append("\n")
            t.append_text(self.note)
        return t

    def on_click(self, event: events.Click) -> None:
        self.focus()
        if event.chain >= 2 or event.button == 1:
            self.screen.connect(self.profile)


class AddTile(Widget, can_focus=True):
    """The dashed '+ New connection' card at the end."""

    def __init__(self) -> None:
        super().__init__(id="tile-add", classes="tile add")

    def render(self) -> Text:
        return Text.assemble("\n", ("＋", f"bold {ORANGE}"), "  ", ("New connection", f"bold {TXT}"), "\n\n",
                             ("a server on this Mac, another computer,\nor over SSH", MUTED))

    def on_click(self) -> None:
        self.screen.action_new()


class AskPasswordScreen(ModalScreen[dict | None]):
    """Password for a connection that has none stored."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, p: dict, why: str) -> None:
        super().__init__()
        self.p, self.why = p, why

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(f"[b]Password for {self.p['user']}[/b]  [dim]{where(self.p)}[/dim]")
            if self.why:
                yield Static(Text(self.why, style="red"), classes="msg")
            yield Label("Password")
            yield Input(password=True, id="ap-pw")
            yield Checkbox("Save it in the macOS Keychain", True, id="ap-store")
            with Horizontal(classes="buttons"):
                yield Button("Connect", variant="primary", id="ap-ok")
                yield Button("Cancel", id="ap-cancel")

    def on_mount(self) -> None:
        self.query_one("#ap-pw", Input).focus()

    @on(Input.Submitted, "#ap-pw")
    @on(Button.Pressed, "#ap-ok")
    def ok(self) -> None:
        self.dismiss({"password": self.query_one("#ap-pw", Input).value,
                      "store": self.query_one("#ap-store", Checkbox).value})

    @on(Button.Pressed, "#ap-cancel")
    def cancel(self) -> None:
        self.dismiss(None)


class HomeScreen(Screen[dict | None]):
    """Returns {"profile": p, "password": pw} for the connection picked, or None (Esc)."""

    BINDINGS = [
        Binding("escape", "leave", "Back"),
        Binding("e", "edit", "Edit"),
        Binding("d", "duplicate", "Duplicate"),
        Binding("n", "new", "New"),
        Binding("w", "new_window", "New window"),
        Binding("delete,backspace", "delete", "Delete"),
        Binding("right,down,j,l", "move(1)", show=False),
        Binding("left,up,k,h", "move(-1)", show=False),
        Binding("enter,space", "connect_focused", "Connect"),
        Binding("alt+q,œ,ctrl+q", "quit_app", "Quit", priority=True),
    ]

    def __init__(self, active_id: str, first: bool = False, auto_connect: str | None = None) -> None:
        super().__init__(id="home")
        self.active_id = active_id
        self.first = first
        self.auto_connect = auto_connect
        self.data = cx.load()
        self.busy = False

    def compose(self) -> ComposeResult:
        n = len(self.data["profiles"])
        with Horizontal(id="home-top"):
            yield Static(Text.assemble(("⛁ ", f"bold {ORANGE}"), ("sql", f"bold {TXT}")), id="home-brand")
            yield Static("", classes="spring")
            yield Static(Text(f"{n} connection{'s' if n != 1 else ''}", style=MUTED), id="home-count")
        with Vertical(id="home-welcome"):
            import editor_tools as _et
            first = not _et.HISTORY.exists()
            yield Static(Text("Welcome to sql 👋" if first else "Welcome back", style=f"bold {TXT}"))
            yield Static(Text("Pick a connection to open it — MySQL, PostgreSQL, SQL Server or SQLite. Your files, results and tools "
                              "open on that server.", style=MUTED))
            if first:
                from paths import keys
                yield Static(keys(Text("New here? Press Enter to connect, open welcome.sql on the left, and press ⌥P any time "
                                  "for practice exercises. ⌨ Keys at the bottom lists every shortcut.", style=MUTED)))
        with Vertical(id="home-body"):
            with Horizontal(id="home-head"):
                yield Static(Text.assemble(("Connections", f"bold {TXT}")), id="home-title")
                yield Static("", classes="spring")
                yield Button("＋ New", id="h-new", compact=True, tooltip="New connection (N)")
                yield Button("⤓ Import…", id="h-import", compact=True, tooltip="Add connections from a .json file")
                yield Button("⤒ Export…", id="h-export", compact=True,
                             tooltip="Save all connections to a .json file (no passwords)")
            yield Static("", id="home-rule")
            with VerticalScroll(id="home-scroll"):
                yield ItemGrid(id="tiles", min_column_width=46, max_column_width=52, stretch_height=False)
        with Horizontal(id="home-actions"):
            yield Button("⚡ Connect", id="h-connect", compact=True)
            yield Button("✎ Edit…", id="h-edit", compact=True)
            yield Button("🪟 New window", id="h-window", compact=True,
                         tooltip="Open this connection in another window, keeping this one (W)")
            yield Button("⧉ Duplicate", id="h-dup", compact=True)
            yield Button("✕ Delete…", id="h-del", compact=True)
            yield Static("", id="home-status")
        from paths import keys
        yield Static(keys(Text.assemble(
            ("Enter", f"bold {TXT}"), " connect   ", ("←→↑↓", f"bold {TXT}"), " move   ",
            ("W", f"bold {TXT}"), " new window   ", ("E", f"bold {TXT}"), " edit   ", ("D", f"bold {TXT}"), " duplicate   ", ("N", f"bold {TXT}"), " new   ",
            ("Del", f"bold {TXT}"), " delete   ", ("Esc", f"bold {TXT}"),
            " " + ("open without connecting" if self.first else "back to the editor") + "   ",
            ("⌥Q", f"bold {TXT}"), " quit", style=DIM)), id="home-keys")

    async def on_mount(self) -> None:
        await self.fill(self.auto_connect)
        p = cx.find(self.data, self.auto_connect) if self.auto_connect else None
        if p:
            self.connect(p)       # opened as a new window on this connection

    async def fill(self, focus_id: str | None = None) -> None:
        grid = self.query_one("#tiles", ItemGrid)
        await grid.remove_children()
        tiles = [Tile(p, p["id"] == self.data["default"]) for p in self.data["profiles"]]
        await grid.mount_all(tiles + [AddTile()])
        n = len(tiles)
        self.query_one("#home-count", Static).update(Text(f"{n} connection{'s' if n != 1 else ''}", style=MUTED))
        self.check_servers([t.profile for t in tiles])
        want = focus_id or self.active_id
        target = next((t for t in tiles if t.profile["id"] == want), tiles[0] if tiles else None)
        if target:
            target.focus()

    @work(thread=True, exclusive=True, group="home-probe")
    def check_servers(self, profiles: list[dict]) -> None:
        for p in profiles:
            up = probe(p)
            self.app.call_from_thread(self._set_online, p["id"], up)

    def _set_online(self, pid: str, up) -> None:
        for t in self.query(Tile):
            if t.profile["id"] == pid:
                t.online = up
                t.refresh()

    @property
    def tiles(self) -> list[Tile]:
        return list(self.query(Tile))

    @property
    def focused_tile(self) -> Tile | None:
        f = self.focused
        if isinstance(f, Tile):
            return f
        ts = self.tiles
        return next((t for t in ts if t.profile["id"] == self.active_id), ts[0] if ts else None)

    def status(self, text, style: str = "") -> None:
        self.query_one("#home-status", Static).update(Text(text, style=style) if isinstance(text, str) else text)

    def action_move(self, step: int) -> None:
        ts = self.tiles
        if not ts:
            return
        cur = self.focused_tile
        i = ts.index(cur) if cur in ts else 0
        ts[(i + step) % len(ts)].focus()

    # ---------------- connect ----------------
    def action_connect_focused(self) -> None:
        t = self.focused_tile
        if t:
            self.connect(t.profile)

    @on(Button.Pressed, "#h-window")
    def action_new_window(self) -> None:
        import windows
        t = self.focused_tile
        if t:
            windows.open_for(self.app, t.profile)

    @on(Button.Pressed, "#h-connect")
    def _connect_btn(self) -> None:
        self.action_connect_focused()

    def connect(self, p: dict, password: str | None = None) -> None:
        if self.busy:
            return
        self.busy = True
        tile = self.query_one(f"#tile-{p['id']}", Tile)
        tile.note = Text("⏳ connecting…", style=YELLOW)
        tile.refresh()
        self.status(f"Connecting to {p['name']}…", YELLOW)
        self.try_connect(copy.deepcopy(p), password)

    @work(thread=True, exclusive=True, group="home-connect")
    def try_connect(self, p: dict, password: str | None) -> None:
        pw = password if password is not None else cx.get_password(p["id"])
        t0 = time.time()
        ok, msg = cx.test(p, pw)
        self.app.call_from_thread(self.connected, p, pw, ok, msg, time.time() - t0)

    def connected(self, p: dict, pw: str | None, ok: bool, msg: str, took: float) -> None:
        self.busy = False
        tile = self.query_one(f"#tile-{p['id']}", Tile)
        if ok:
            tile.note = None
            self.dismiss({"profile": cx.find(self.data, p["id"]) or p, "password": pw})
            return
        first = msg.split("\n")[1] if "\n" in msg else msg
        tile.note = Text("✗ " + first[:70], style=RED)
        tile.refresh()
        self.status(Text(msg.replace("\n", "  "), style=RED))
        if "Access denied" in msg:
            def got(res):
                if res is None:
                    return
                if res["store"] and res["password"]:
                    try:
                        cx.set_password(p["id"], res["password"])
                    except Exception as e:
                        self.app.notify(f"Keychain refused: {e}", severity="warning")
                self.connect(p, res["password"])
            self.app.push_screen(AskPasswordScreen(p, "The server said: access denied. Type the password."), got)

    # ---------------- manage ----------------
    async def reload(self, focus_id: str | None = None) -> None:
        self.data = cx.load()
        await self.fill(focus_id)

    def action_edit(self, new: bool = False) -> None:
        from conn_ui import ConnectionsScreen
        t = self.focused_tile
        pid = t.profile["id"] if t else self.active_id

        async def done(res) -> None:
            await self.reload(res["profile"]["id"] if res else pid)
            if res:
                self.connect(res["profile"], res["password"])
        scr = ConnectionsScreen(pid)
        self.app.push_screen(scr, done)
        if new:
            self.app.call_after_refresh(scr.add_new)

    @on(Button.Pressed, "#h-edit")
    def _edit_btn(self) -> None:
        self.action_edit()

    @on(Button.Pressed, "#h-new")
    def action_new(self) -> None:
        self.action_edit(new=True)

    @on(Button.Pressed, "#h-dup")
    async def action_duplicate(self) -> None:
        t = self.focused_tile
        if not t:
            return
        p = copy.deepcopy(cx.find(self.data, t.profile["id"]))
        p["id"] = cx.new_profile()["id"]
        p["name"] += " (copy)"
        self.data["profiles"].append(p)
        cx.save(self.data)
        await self.fill(p["id"])
        self.status(f"⧉ Made {p['name']}. Press E to change it.", GREEN)

    @on(Button.Pressed, "#h-del")
    def action_delete(self) -> None:
        from workbench import ConfirmScreen
        t = self.focused_tile
        if not t:
            return
        p = t.profile

        async def go(yes) -> None:
            if not yes:
                return
            cx.clear_password(p["id"])
            self.data["profiles"] = [x for x in self.data["profiles"] if x["id"] != p["id"]]
            if self.data["default"] == p["id"]:
                self.data["default"] = self.data["profiles"][0]["id"] if self.data["profiles"] else ""
            cx.save(self.data)
            await self.fill()
            if self.data["profiles"]:
                self.status(f"Deleted {p['name']}. Its databases are untouched.", MUTED)
            else:
                self.status("No connections left. Click ＋ to add one.", YELLOW)
        self.app.push_screen(ConfirmScreen(f"Delete the connection “{p['name']}”?",
                                           "Only the saved connection goes (and its Keychain password). "
                                           "The server and its data are not touched.",
                                           "Delete", danger=True), go)

    @on(Button.Pressed, "#h-export")
    def export(self) -> None:
        def save(path: str) -> None:
            if not path.lower().endswith(".json"):
                path += ".json"
            out = {"exported_by": "sql", "profiles": cx.load()["profiles"]}
            with open(path, "w") as f:
                json.dump(out, f, indent=2)
            self.status(f"⤒ Saved {len(out['profiles'])} connection(s) to {path} (no passwords)", GREEN)
        self.app.finder("save", save, "Export connections", "sql-connections.json")

    @on(Button.Pressed, "#h-import")
    def import_(self) -> None:
        async def load(path: str) -> None:
            try:
                with open(path) as f:
                    raw = json.load(f)
                incoming = raw["profiles"] if isinstance(raw, dict) else raw
                assert isinstance(incoming, list)
            except Exception as e:
                self.status(f"Can't read {path}: {e}", RED)
                return
            have = {p["id"] for p in self.data["profiles"]}
            names = {p["name"] for p in self.data["profiles"]}
            added = 0
            for p in incoming:
                if not isinstance(p, dict) or not p.get("name"):
                    continue
                base = cx.default_profile()
                base.update({k: v for k, v in p.items() if k in base or k == "description"})
                if base["id"] in have:
                    base["id"] = cx.new_profile()["id"]
                if base["name"] in names:
                    base["name"] += " (imported)"
                self.data["profiles"].append(base)
                added += 1
            cx.save(self.data)
            await self.reload()
            self.status(f"⤓ Added {added} connection(s). Passwords are not in the file — you'll be asked.",
                        GREEN)
        self.app.finder("file", load, "Choose a connections .json file")

    def action_leave(self) -> None:
        self.dismiss(None)

    def action_quit_app(self) -> None:
        self.app.action_quit_app()
