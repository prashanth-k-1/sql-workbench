"""sql: a two-pane terminal SQL editor.

Left: files and folders (.sql only). Right: editor on top, output below.
Start it with the `sql` command:
    sql                 open ~/sql
    sql <folder>        open that folder
    sql <file.sql>      open that file (created if missing)
    sql <database>      use that database
"""

from __future__ import annotations

import csv
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import connections as cx  # noqa: E402
import db as dbx  # noqa: E402
from conn_ui import ConnectionsScreen  # noqa: E402
import design  # noqa: E402
from paths import IN_SQL_APP, keys  # noqa: E402
design.navy_code_theme()
import editor_tools as et
import engines  # noqa: E402
import coach  # noqa: E402
import prefs  # noqa: E402
import snapshot  # noqa: E402
from editor_tools import Completer, ResultPane, Schema  # noqa: E402
from practice import PracticePanel  # noqa: E402
from workbench import (ConfirmScreen, DbTree, ERPane, FormScreen, ImportScreen,  # noqa: E402
                       NewTableScreen, ObjectPane, ServerPane, TablePane, err_text, pane_id)

from rich.style import Style
from textual.reactive import reactive
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (Button, Checkbox, DirectoryTree, Input, Tab, Tabs, OptionList, RichLog, Select, Static,
                             TabbedContent, TabPane, TextArea, Tree)
from textual.widgets.option_list import Option
from textual.widgets._tabbed_content import ContentTabs

HOME_SQL = Path.home() / "sql"
SYSTEM_DBS = {"information_schema", "performance_schema", "mysql", "sys"}


def short(p: Path) -> str:
    s = str(p)
    home = str(Path.home())
    return "~" + s[len(home):] if s.startswith(home) else s


def osascript(script: str) -> str | None:
    """Run AppleScript; return its output, or None if the user cancelled."""
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def as_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


# What Option+key types on a US keyboard when the terminal does NOT send Option
# as Meta (e.g. JDK's terminal). The editor turns these into actions instead of text.
OPTION_SYMBOLS = {"®": "run", "ß": "save", "ø": "open", "∂": "database", "¬": "toggle_focus",
                  "†": "toggle_sidebar", "∑": "close_tab", "œ": "quit_app", "˚": "connections",
                  "ƒ": "format_sql", "˙": "history", "“": "prev_file", "‘": "next_file"}


OPTION_KEYS = {"registered_sign": "run", "ß": "save", "ø": "open", "partial_differential": "database",
               "not_sign": "toggle_focus", "dagger": "toggle_sidebar", "n_ary_summation": "close_tab",
               "œ": "quit_app", "ring_above": "connections", "latin_small_letter_f_with_hook": "format_sql",
               "dot_above": "history"}


class SqlEditor(TextArea):
    """The SQL editor: Option-key actions plus the autocomplete pop-up."""

    show_hidden = reactive(False)   # Workbench: View ▸ Show hidden characters

    def watch_show_hidden(self) -> None:
        cache = getattr(self, "_line_cache", None)   # drawn lines are cached; redraw them all
        if cache is not None:
            cache.clear()
        self.refresh()

    def get_line(self, line_index: int) -> Text:
        line = super().get_line(line_index)
        if not self.show_hidden:
            return line
        plain = line.plain
        mark = Style(color=design.MUTED, dim=True)
        dotted = Text(plain.replace(" ", "·") + "¶", end="", no_wrap=True)   # same length + the line end
        for i, ch in enumerate(plain):
            if ch == " ":
                dotted.stylize(mark, i, i + 1)
        dotted.stylize(mark, len(plain), len(plain) + 1)
        return dotted

    async def _on_key(self, event) -> None:
        action = OPTION_SYMBOLS.get(event.character or "") or OPTION_KEYS.get(event.key)
        if action:
            event.stop()
            event.prevent_default()
            await self.app.run_action(action)
            return
        comp = self.app.query_one("#completer", Completer)
        if event.key == "ctrl+a":                       # select everything in the file
            event.stop()
            event.prevent_default()
            self.select_all()
            return
        if event.key == "ctrl+x" and not self.selected_text:   # nothing selected: cut the whole line
            event.stop()
            event.prevent_default()
            row = self.cursor_location[0]
            last = self.document.line_count - 1
            start, end = (row, 0), ((row + 1, 0) if row < last else (row, len(self.document.get_line(row))))
            if row == last and row > 0:
                start = (row - 1, len(self.document.get_line(row - 1)))
            text = self.get_text_range(start, end)
            self.line_clip = text.lstrip("\n") + ("" if text.endswith("\n") else "\n")
            self.app.copy_to_clipboard(self.line_clip)
            self.delete(start, end)
            self.move_cursor((min(row, self.document.line_count - 1), 0))
            return
        if event.key == "ctrl+v" and not self.selected_text and getattr(self, "line_clip", None) \
                and self.app.clipboard == self.line_clip:   # a cut line goes back in as a whole line
            event.stop()
            event.prevent_default()
            row = self.cursor_location[0]
            self.insert(self.line_clip, (row, 0))
            self.move_cursor((row + 1, 0))
            return
        if event.key == "tab" and not self.selected_text and self.try_snippet():
            event.stop()
            event.prevent_default()
            comp.display = False
            return
        if comp.display:
            if event.key in ("down", "up"):
                event.stop()
                event.prevent_default()
                i = (comp.highlighted or 0) + (1 if event.key == "down" else -1)
                comp.highlighted = max(0, min(comp.option_count - 1, i))
                return
            if event.key in ("tab", "enter"):
                event.stop()
                event.prevent_default()
                self.accept_completion(comp.choice)
                return
            if event.key == "escape":
                event.stop()
                event.prevent_default()
                comp.display = False
                return
        if event.key in ("ctrl+space", "ctrl+@"):
            event.stop()
            event.prevent_default()
            self.update_completion(force=True)
            return
        await super()._on_key(event)
        ch = event.character or ""
        if ch and (ch.isalnum() or ch in "_."):
            self.update_completion()
        elif event.key == "backspace" and comp.display:
            self.update_completion()
        else:
            comp.display = False

    def try_snippet(self) -> bool:
        """name + Tab → the snippet's template."""
        import snippets
        row, col = self.cursor_location
        line = self.document.get_line(row)
        m = re.search(r"(?:^|[^\w.])(\w+)$", line[:col])
        if not m:
            return False
        snips = snippets.load()
        body = snips.get(m.group(1))
        if body is None:
            body = {k.lower(): v for k, v in snips.items()}.get(m.group(1).lower())
        if body is None:
            return False
        start = col - len(m.group(1))
        indent = line[:len(line) - len(line.lstrip())]
        text, at = snippets.expand(body, indent)
        self.replace(text, (row, start), (row, col))
        base = self.document.get_index_from_location((row, start))
        self.move_cursor(self.document.get_location_from_index(base + at))
        return True

    def update_completion(self, force: bool = False) -> None:
        comp = self.app.query_one("#completer", Completer)
        row, col = self.cursor_location
        word = et.word_before(self.document.get_line(row), col)
        if not force and len(word) < 2 and not word.endswith("."):
            comp.display = False
            return
        items = et.suggestions(self.app.sql_schema, self.text, word)
        if not items:
            comp.display = False
            return
        cur = self.cursor_screen_offset
        box = comp.parent.content_region
        x = max(0, min(cur.x - box.x - len(word.rpartition(".")[2]), box.width - 46))
        y = cur.y - box.y + 1
        if y + min(len(items), 8) + 2 > box.height:  # no room below: open above the cursor
            y = max(0, y - min(len(items), 8) - 3)
        comp.show_items(items, x, y)

    def accept_completion(self, choice: str | None) -> None:
        comp = self.app.query_one("#completer", Completer)
        comp.display = False
        if not choice:
            return
        row, col = self.cursor_location
        line = self.document.get_line(row)
        raw = re.search(r"[\w`]*$", line[:col]).group(0)
        self.replace(choice, (row, col - len(raw)), (row, col))


class SqlTree(DirectoryTree):
    """Folder tree that shows only folders and .sql files."""

    def filter_paths(self, paths):
        return [
            p for p in paths
            if not p.name.startswith(".") and (p.is_dir() or p.suffix.lower() in (".sql", ".sqlmodel", ".mwb"))
        ]


# ---------------- pop-up screens ----------------

class OpenScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("[b]Open[/b]  [dim](a Finder window will appear)[/dim]")
            yield OptionList(
                Option("📁  Open a folder…", id="folder"),
                Option("📄  Open a .sql file…", id="file"),
                Option("🏠  Back to ~/sql", id="home"),
            )

    @on(OptionList.OptionSelected)
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)


class NameScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, where: Path) -> None:
        super().__init__()
        self.where = where

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(f"[b]New file or folder[/b] in [cyan]{short(self.where)}[/cyan]")
            yield Input(placeholder="lesson2    (end with / to make a folder, e.g. joins/)")
            yield Static("[dim]Enter to create · Esc to cancel[/dim]")

    @on(Input.Submitted)
    def done(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)


class DbScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, dbs: list[str], current: str) -> None:
        super().__init__()
        self.dbs, self.current = dbs, current

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static("[b]Choose a database[/b]")
            yield OptionList(*[
                Option(("● " if d == self.current else "  ") + d, id=d) for d in self.dbs
            ])
            yield Input(placeholder="or type a new database name and press Enter")

    @on(OptionList.OptionSelected)
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    @on(Input.Submitted)
    def typed(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)


# ---------------- main app ----------------

class SqlPractice(App):
    TITLE = "sql"
    CSS = """
    Screen { layout: vertical; }
    #topbar { height: 1; background: $primary; color: $text; padding: 0 1; }
    #main { height: 1fr; }
    #sidebar { width: 36; border-right: solid $primary; }
    #sidebar TabPane { padding: 0; }
    #side-title { height: 1; padding: 0 1; color: $text-muted; }
    SqlTree, DbTree { height: 1fr; }
    #work { width: 1fr; }
    #work > ContentSwitcher > TabPane { padding: 0; }
    .toolbar { height: 1; background: $boost; }
    .toolbar Button { margin: 0 1 0 0; min-width: 3; }
    .pageinfo { width: auto; height: 1; color: $text-muted; }
    .inner { height: 1fr; }
    .inner TabPane { padding: 0; }
    #grid, #colgrid { height: 1fr; }
    .keys { height: auto; max-height: 12; padding: 0 1; }
    .status { height: auto; max-height: 4; padding: 0 1; background: $boost; }
    #ddl { height: 1fr; }
    #srv-dbs, #srv-users, #srv-procs { height: auto; max-height: 14; margin-bottom: 1; }
    ServerPane .toolbar { margin-top: 0; }
    #u-status { margin-bottom: 1; }
    ServerPane Label { margin-top: 1; padding: 0 1; }
    #srv-info { padding: 1 1 0 1; }
    #er { padding: 1 1; width: auto; }
    #filebar { height: 1; padding: 0 1; background: $boost; }
    #editor { height: 1fr; border: none; }
    #outbar { width: 1fr; height: 1; padding: 0 1; color: $text-muted; }
    #edbar Select { width: 22; }
    #results { height: 2fr; }
    #results TabPane { padding: 0; }
    #output { height: 1fr; padding: 0 1; }
    .rgrid { height: 1fr; }
    .xgrid { height: auto; max-height: 12; }
    .osql { height: 1fr; }
    .smallgrid { height: auto; max-height: 12; margin-bottom: 1; }
    .sub { padding: 0 1; margin-top: 1; }
    #i-cols { height: auto; max-height: 12; }
    #cards { grid-size: 4; grid-gutter: 1 2; padding: 1; height: auto; }
    .card { height: 8; border: round $primary-darken-2; padding: 0 1; }
    .card .big { height: 1; }
    .card Sparkline { height: 3; }
    #rp-pick { width: 46; }
    #v-search { width: 40; }
    #v-tabs { height: 1fr; }
    #cmp-src, #cmp-dst { width: 24; }
    #pick-list { height: auto; max-height: 16; margin: 1 0; }
    #mg-tables { height: auto; max-height: 10; }
    #r-list { height: auto; max-height: 12; }
    .r-note { height: 1; padding: 0 1; }
    #filetabs { height: 2; }
    #findbar { height: 1; padding: 0 1; background: $panel; }
    #findbar Input { width: 1fr; margin-right: 1; background: $surface; }
    #findbar Checkbox { margin-right: 1; }
    #findbar Button { margin-right: 1; min-width: 3; }
    #fd-count { width: 16; color: $text-muted; }
    #lg-filter { width: 1fr; }
    #op-search { width: 1fr; background: $panel; margin: 0 1; }
    #lg-filter { background: $panel; margin: 0 1; }
    #options-pane .toolbar Select { width: 16; margin-right: 1; }
    #op-grid { height: 1fr; }
    #op-about { height: auto; min-height: 2; }
    #lg-lqt { width: 8; }
    #logs-pane .toolbar Select { width: 22; margin-right: 1; }
    #logs-pane .toolbar Checkbox { margin-right: 1; }
    #lg-state { width: auto; margin-right: 2; }
    #lg-text { height: 1fr; background: $surface; padding: 0 1; }
    .bk-cols { height: auto; max-height: 70%; }
    .bk-col { width: 1fr; height: auto; padding: 0 1; }
    .bk-head { color: $primary; margin-bottom: 1; }
    .bk-row { height: auto; }
    .bk-row Input { width: 1fr; }
    .bk-row Button { margin: 1 0 0 1; }
    #bk-dbs { height: auto; max-height: 10; }
    #rs-recent { height: auto; max-height: 8; }
    #bk-go, #rs-go { margin-top: 1; }
    .bk-col Label { margin-top: 1; color: $text-muted; }
    .bk-col Checkbox { border: none; height: 1; padding: 0; background: transparent; }
    .bk-col Select { height: 1; }
    .bk-col SelectCurrent { border: none; height: 1; }
    .bk-col SelectionList { border: none; }
    .bk-row Input { height: 1; border: none; }
    .bk-row Button { margin: 0 0 0 1; }
    #bk-progress { height: auto; padding: 0 1; margin-top: 1; }
    #bk-log { height: 1fr; min-height: 5; border-top: solid $panel; }
    #mg-log { height: 1fr; min-height: 6; background: $boost; }
    #h-tabs { height: 1fr; }
    #h-list, #s-list { height: 1fr; margin: 1 0 0 0; }
    .hpreview { height: auto; max-height: 10; padding: 0 1; background: $boost; margin: 1 0; }
    #s-name { width: 1fr; }
    #editor-tab { layers: base overlay; }
    .dialog { width: 64; height: auto; max-height: 90%; padding: 1 2;
              background: $surface; border: thick $primary; }
    .dialog.wide { width: 84; }
    .dialog.designer { width: 110; height: 90%; }
    OpenScreen, NameScreen, DbScreen, ConfirmScreen, FormScreen, ColumnScreen, NewTableScreen, ImportScreen,
    UserScreen, PasswordScreen, AccessScreen, ConnectionsScreen, FileScreen, HistoryScreen, IndexScreen, ForeignKeyScreen, VarScreen, PickScreen, MigrateScreen, LimitsScreen, RolesScreen, OptionScreen, ValueScreen, AskPasswordScreen, SearchScreen {
        align: center middle; }
    .dialog OptionList { height: auto; max-height: 14; margin: 1 0; }
    #search-box { width: 90; }
    #search-box OptionList { max-height: 20; min-height: 3; }
    .dialog .msg { margin: 1 0; color: $text-muted; }
    .dialog .form { height: auto; max-height: 24; }
    .dialog .row { height: auto; }
    .dialog .row Vertical { height: auto; }
    .dialog .row Input { width: 1fr; }
    .dialog .checks { height: auto; margin: 1 0; }
    .dialog .checks Checkbox { width: auto; }
    .dialog .buttons { height: auto; margin-top: 1; align-horizontal: right; }
    .dialog .buttons.left { align-horizontal: left; margin-top: 0; }
    .dialog .buttons.left Button { width: auto; min-width: 3; margin: 0 2 0 0; }
    .dialog .buttons Button { margin-left: 1; }
    .dialog Label { margin-top: 1; }
    .designer #t-cols { height: 10; }
    .dialog.conns { width: 120; height: 92%; }
    #c-body { height: 1fr; }
    #c-side { width: 30; margin-right: 1; }
    #c-list { height: 1fr; max-height: 100%; margin: 1 0; }
    #c-side > Button { width: 100%; margin-top: 1; }
    #c-form { width: 1fr; }
    #c-form .row { height: auto; }
    #c-form .cf { width: 1fr; height: auto; margin-right: 1; }
    #c-tabs { height: 1fr; }
    #c-tabs TabPane { padding: 0 1; }
    #c-form .hint, .dialog .hint { color: $text-muted; height: auto; }
    #c-result { min-height: 3; margin-top: 1; }
    #c-form Checkbox { margin-top: 1; }
    .dialog.designer #f-text { height: 1fr; }
    .designer #t-sql { height: 1fr; min-height: 6; }
    """ + design.CSS
    BINDINGS = [
        # Option (⌥) shortcuts. Each lists two keys: "alt+x" is what a terminal with
        # "Option as Meta" sends; the symbol (®, ß, ø…) is what Option+key types when
        # that setting is off (US keyboard), so both kinds of terminal work.
        Binding("alt+r,registered_sign", "run", "Run", key_display="⌥R", priority=True),
        Binding("alt+s,ß", "save", "Save", key_display="⌥S", priority=True),
        Binding("alt+n", "new", "New file/folder", key_display="⌥N", priority=True),
        Binding("alt+o,ø", "open", "Open (Finder)", key_display="⌥O", priority=True),
        Binding("alt+d,partial_differential", "database", "Database", key_display="⌥D", priority=True),
        Binding("alt+l,not_sign", "toggle_focus", "Sidebar ⇄ Editor", key_display="⌥L", priority=True),
        Binding("alt+t,dagger", "toggle_sidebar", "Files ⇄ Database", key_display="⌥T", priority=True),
        Binding("alt+k,ring_above", "connections", "Connections", key_display="⌥K", priority=True),
        Binding("alt+g,copyright", "home", "Home (connections)", key_display="⌥G", priority=True),
        Binding("alt+enter", "run_statement", "Run statement", key_display="⌥↵", show=False, priority=True),
        Binding("alt+e", "explain", "Explain", key_display="⌥E", show=False, priority=True),
        Binding("alt+f,latin_small_letter_f_with_hook", "format_sql", "Format", key_display="⌥F",
                show=False, priority=True),
        Binding("alt+h,dot_above", "history", "History", key_display="⌥H", show=False, priority=True),
        Binding("alt+w,n_ary_summation", "close_tab", "Close tab", key_display="⌥W", priority=True),
        Binding("alt+q,œ", "quit_app", "Quit", key_display="⌥Q", priority=True),
        # The old Ctrl keys still work, just hidden from the footer.
        Binding("f5", "run", "Run", show=False, priority=True),
        Binding("f6,alt+j", "search_objects", "Search objects", key_display="F6", priority=True),
        Binding("f1", "toggle_help", "Context help", show=False, priority=True),
        Binding("alt+p,pi", "practice", "Practice", key_display="⌥P", show=False, priority=True),
        Binding("f12", "show_keys", "Keys", show=False),
        Binding("f2", "practice_check", "Check answer", show=False, priority=True),
        Binding("alt+i", "tutor", "AI tutor", key_display="⌥I", show=False, priority=True),
        Binding("alt+shift+e", "explain_query", "What does this query do?", key_display="⇧⌥E", show=False,
                priority=True),
        Binding("alt+shift+r", "run_new", "Run new statements", show=False, priority=True),
        Binding("alt+up", "prev_command", "Previous command", show=False, priority=True),
        Binding("alt+down", "next_command", "Next command", show=False, priority=True),
        Binding("ctrl+f", "find", "Find & replace", show=False, priority=True),
        Binding("ctrl+g,f3", "find_next", "Find next", show=False, priority=True),
        Binding("ctrl+pagedown,alt+right_square_bracket,left_single_quotation_mark", "next_file", "Next file tab",
                show=False, priority=True),
        Binding("ctrl+pageup,alt+left_square_bracket,left_double_quotation_mark", "prev_file", "Previous file tab",
                show=False, priority=True),
        Binding("ctrl+r", "run", show=False, priority=True),
        Binding("ctrl+s", "save", show=False, priority=True),
        Binding("ctrl+n", "new", show=False, priority=True),
        Binding("ctrl+o", "open", show=False, priority=True),
        Binding("ctrl+d", "database", show=False, priority=True),
        Binding("ctrl+l", "toggle_focus", show=False, priority=True),
        Binding("ctrl+t", "toggle_sidebar", show=False, priority=True),
        Binding("ctrl+w", "close_tab", show=False, priority=True),
        Binding("ctrl+q", "quit_app", show=False, priority=True),
        Binding("ctrl+k", "connections", show=False, priority=True),
    ]

    def __init__(self, root: Path, db: str, start_file: Path | None, show_home: bool = False) -> None:
        super().__init__()
        self.show_home = show_home
        self.root = root
        self.db = db
        self.start_file = start_file
        self.current: Path | None = None
        self.saved_text = ""
        self.open_files: dict[str, Path] = {}        # tab id -> file
        self.view_state: dict[Path, tuple] = {}      # file -> (cursor, scroll)
        self.tab_seq = 0
        self.switching = False
        self.sql_schema = Schema()
        self.run_conn_id: int | None = None
        # one session connection kept open between runs (like Workbench), so
        # transactions, @variables, temporary tables and USE survive
        self.sess = None
        self.sess_db: str | None = None
        self.autocommit = True
        self.last_error_text = ""
        self.in_tx = False
        self.stop_on_error = False
        from context_help import HelpIndex
        self.help_index = HelpIndex()
        self.help_on = True
        self.help_last: tuple = ()
        self.hist_pos = -1
        self.stop_requested = False

    # ----- layout -----
    FOOT = [("⌂", "Home", "home", "⌥G"), ("↓", "Save", "save", "⌥S"),
            ("⛁", "Database", "database", "⌥D"), ("⇄", "Connections", "connections", "⌥K")]

    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(Text(" ⛁ sql ", style=f"bold {design.ON_ACCENT} on {design.ORANGE}"), id="t-brand")
            yield Static(id="t-conn")
            yield Static("/", classes="sep")
            yield Static(id="t-db")
            yield Static("", classes="spring")
            yield Static(id="t-tx")
        with Horizontal(id="main"):
            with TabbedContent(id="sidebar"):
                with TabPane("📁 Files", id="files-tab"):
                    with Horizontal(id="side-head"):
                        yield Button("＋ New file", id="b-newfile", compact=True,
                                     tooltip="A new .sql file for another query (same database)  ⌥N")
                    yield SqlTree(self.root, id="tree")
                with TabPane("⛁ Database", id="db-tab"):
                    yield DbTree(id="dbtree")
            with Vertical(id="right"):
                with TabbedContent(id="work"):
                    with TabPane("✎ Editor", id="editor-tab"):
                        yield Static(Text.assemble(
                            ("No file open\n", "bold"),
                            (keys("← Pick a .sql file on the left, or press ⌥N to create one."), design.MUTED)),
                            id="nofile")
                        yield Tabs(id="filetabs")
                        yield Static(id="filebar")
                        with Horizontal(id="findbar"):
                            yield Input(placeholder="Find", id="fd-find", compact=True)
                            yield Input(placeholder="Replace with", id="fd-repl", compact=True)
                            yield Checkbox("Aa", False, id="fd-case", compact=True, tooltip="Match case")
                            yield Checkbox("Word", False, id="fd-word", compact=True, tooltip="Whole words only")
                            yield Checkbox(".*", False, id="fd-regex", compact=True, tooltip="Regular expression")
                            yield Button("↑", id="fd-prev", compact=True, tooltip="Previous (shift+enter)")
                            yield Button("↓", id="fd-next", compact=True, tooltip="Next (enter / ctrl+G)")
                            yield Button("Replace", id="fd-one", compact=True)
                            yield Button("All", id="fd-all", compact=True, tooltip="Replace all")
                            yield Static("", id="fd-count")
                            yield Button("✕", id="fd-close", compact=True, tooltip="Close (esc)")
                        with Horizontal(id="edrow"):
                            yield SqlEditor.code_editor("", language="sql", theme="vscode_dark", id="editor")
                            with Vertical(id="helppanel"):
                                with Horizontal(id="help-head"):
                                    yield Static(Text("📖 Context help", style="bold"), id="help-title")
                                    yield Button("✕", id="help-close", compact=True, tooltip="Hide (F1)")
                                with VerticalScroll(id="help-scroll"):
                                    yield Static(id="help-body")
                            yield PracticePanel(id="practice")
                        yield Completer(id="completer")
                        with Horizontal(id="edbar"):
                            yield Button("▶ Run all  ⌥R", id="b-run", compact=True,
                                         tooltip="Run the whole file (or the selected text)")
                            yield Button("▶ Statement  ⌥↵", id="b-stmt", compact=True,
                                         tooltip="Run only the statement the cursor is in")
                            yield Button("⤼ Run new  ⇧⌥R", id="b-new", compact=True,
                                         tooltip="Run the file but skip statements that already ran OK\n"
                                                 "(no more 'table already exists')")
                            yield Button("■ Stop", id="b-stop", compact=True, disabled=True)
                            yield Static("│", classes="vsep")
                            yield Button("◇ Explain  ⌥E", id="b-explain", compact=True,
                                         tooltip="How MySQL runs the query, with a verdict")
                            yield Button("≡ Format  ⌥F", id="b-format", compact=True)
                            yield Static("│", classes="vsep")
                            yield Button("☑ Auto-commit", id="b-auto", compact=True,
                                         tooltip="ON: every statement is saved at once.\nOFF: changes wait "
                                                 "until you press ✓ Commit (or ↶ Rollback to undo them).")
                            yield Button("✓ Commit", id="b-commit", compact=True, disabled=True,
                                         tooltip="Save every change of the open transaction")
                            yield Button("↶ Rollback", id="b-rollback", compact=True, disabled=True,
                                         tooltip="Undo every change since the transaction started")
                            yield Static("│", classes="vsep")
                            yield Button("🎓 Practice  ⌥P", id="b-practice", compact=True,
                                         tooltip="Exercises with automatic checking")
                            yield Button("☰ More", id="b-more", compact=True,
                                         tooltip="Every tool and setting, grouped")
                            yield Static("", id="outbar")
                            yield Static("│", classes="vsep")
                            yield Select([("Show 100 rows", 100), ("Show 1000 rows", 1000),
                                          ("Show 10000 rows", 10000), ("Show all rows", 0)],
                                         value=1000, allow_blank=False, compact=True, id="limit")
                with TabbedContent(id="results"):
                    with TabPane(">_ Output", id="out-tab"):
                        yield RichLog(id="output", wrap=False, markup=False, highlight=False,
                                      auto_scroll=False)
        with Horizontal(id="footbar"):
            for icon, label, action, key in self.FOOT:
                yield Button(Text.assemble((keys(key), design.FAINT), "  ", label), id=f"f-{action}", compact=True,
                             tooltip=keys(f"{label}  ({key})"))
            yield Static("", classes="spring")
            yield Button(Text.assemble(("F12", design.FAINT), "  Keys"), id="f-keys", compact=True,
                         tooltip="Every keyboard shortcut")
            yield Button(Text.assemble((keys("⌥Q"), design.FAINT), "  Quit"), id="f-quit_app", compact=True,
                         tooltip=keys("Quit  (⌥Q)"))

    @on(Button.Pressed, "#b-newfile")
    def new_file_pressed(self) -> None:
        self.action_new()

    @on(Button.Pressed, "#footbar Button")
    async def foot_pressed(self, event: Button.Pressed) -> None:
        action = event.button.id[2:]
        if action == "keys":
            import shortcuts
            self.push_screen(shortcuts.KeysScreen())
            return
        await self.run_action("command_palette" if action == "palette" else action)

    @on(TabbedContent.TabActivated, "#work")
    def work_tab_changed(self, event: TabbedContent.TabActivated) -> None:
        # the Output panel belongs to the editor; other tabs (tables, server...) get the full height
        self.query_one("#results").set_class(event.pane.id != "editor-tab", "solo")

    SHORT = {"new": "New", "open": "Open", "toggle_focus": "Focus", "toggle_sidebar": "Files/DB",
             "connections": "Conn", "close_tab": "Close", "home": "Home", "quit_app": "Quit", "database": "DB",
        "save": "Save", "run": "Run"}

    def set_status(self, text) -> None:
        """Run status, shown in the Output panel's top border."""
        self.query_one("#results").border_title = text

    EDBAR = {"b-run": ("▶ Run all  ⌥R", "▶ Run all", "▶ Run", "▶ Run"),
             "b-stmt": ("▶ Statement  ⌥↵", "▶ Statement", "▶ Stmt", "▶ Stmt"),
             "b-new": ("⤼ Run new  ⇧⌥R", "⤼ Run new", "⤼ New", "⤼"),
             "b-explain": ("◇ Explain  ⌥E", "◇ Explain", "◇ Explain", "◇"),
             "b-stop": ("■ Stop", "■ Stop", "■", "■"),
             "b-format": ("≡ Format  ⌥F", "≡ Format", "≡", "≡"),
             "b-practice": ("✦ Practice  ⌥P", "✦ Practice", "✦ Practice", "✦"),
             "b-commit": ("✓ Commit", "✓ Commit", "✓ Commit", "✓"),
             "b-rollback": ("↶ Rollback", "↶ Rollback", "↶ Rollback", "↶"),
             "b-more": ("☰ More", "☰ More", "☰ More", "☰")}
    AUTO_LABELS = ("Auto-commit", "Auto-commit", "Auto", "")
    EDBAR_HIDDEN = ("b-new",)   # Run new and Auto-commit live in ☰ More

    def fit_edbar(self, level: int = 0) -> None:
        """Longest toolbar labels that fit (Practice and More must never fall off the end).
        Try a size, let the layout settle, and step down while the last button sticks out."""
        try:
            bar = self.query_one("#edbar")
        except Exception:
            return
        self.edbar_level = level
        for bid, labels in self.EDBAR.items():
            try:
                btn = self.query_one(f"#{bid}", Button)
                btn.label = keys(labels[min(level, 3)])
                if bid in ("b-commit", "b-rollback"):
                    continue
                btn.display = (bid not in self.EDBAR_HIDDEN
                               and not (bid == "b-stop" and btn.disabled)
                               and not (level >= 4 and bid in ("b-format", "b-explain")))
            except Exception:
                pass
        try:
            self.query_one("#limit").display = False
            self.query_one("#b-auto").display = False
            for v in self.query("#edbar .vsep"):
                v.display = False
            self.update_tx()
        except Exception:
            pass
        for b in bar.query(Button):
            b.refresh(layout=True)
        bar.refresh(layout=True)

        def check() -> None:
            try:
                edge = self.query_one("#b-more").region.right
                limit_ = bar.content_region.right
            except Exception:
                return
            if edge > limit_ and level < 4:
                self.fit_edbar(level + 1)
        self.call_after_refresh(check)

    def on_resize(self, event) -> None:
        w = event.size.width
        for icon, label, action, _key in self.FOOT:
            b = self.query_one(f"#f-{action}", Button)
            b.label = (Text.assemble((keys(_key), design.FAINT), "  ", label) if w >= 110 else
                       Text(label) if w >= 70 else Text(icon))
        # editor toolbar: measured once the new layout is in place
        self.call_after_refresh(self.fit_edbar)
        try:
            self.update_tx()
        except Exception:
            pass

    def show_editor(self, on: bool) -> None:
        self.query_one("#filetabs").display = on
        if not on:
            self.query_one("#findbar").display = False
        self.query_one("#practice").display = False
        self.query_one("#nofile").display = not on
        self.query_one("#filebar").display = False
        self.editor.display = on

    # ----- the terminal's own blinking line cursor (instead of a drawn block) -----
    POINTER_HAND = {"Button", "Tab", "ContentTab", "Checkbox", "RadioButton", "Select", "SelectCurrent",
                    "OptionList", "SelectOverlay", "Tree", "DbTree", "SqlTree", "DirectoryTree", "DataTable",
                    "RGrid", "Tile", "AddTile", "Switch", "Collapsible", "CollapsibleTitle"}
    POINTER_TEXT = {"TextArea", "SqlEditor", "Input"}

    def pointer_for(self, widget) -> str:
        node = widget
        while node is not None and node is not self:
            name = type(node).__name__
            if name in ("ERCanvas", "ModelCanvas"):
                return "grab"
            if name in self.POINTER_TEXT:
                return "default" if getattr(node, "read_only", False) else "text"
            if name in self.POINTER_HAND or getattr(node, "id", None) == "t-conn":
                return "pointer"
            node = node.parent
        return "default"

    def set_pointer(self, shape: str) -> None:
        """OSC 22: ask the terminal for a mouse pointer shape (Ghostty, kitty, WezTerm, foot…).
        Terminals that don't know it (macOS Terminal) simply ignore it."""
        if self.is_headless or self._driver is None or getattr(self, "_pointer", None) == shape:
            return
        self._pointer = shape
        try:
            self._driver.write(f"\x1b]22;{shape}\x1b\\")
            self._driver.flush()
        except Exception:
            pass

    def _set_mouse_over(self, widget, hover_widget) -> None:
        super()._set_mouse_over(widget, hover_widget)
        try:
            self.set_pointer(self.pointer_for(widget) if widget is not None else "default")
        except Exception:
            pass

    TEXT_WIDGETS = (TextArea, Input)

    def term_cursor(self, show: bool) -> None:
        """Show the real terminal cursor as a blinking thin line where you type; hide it elsewhere."""
        if self.is_headless or self._driver is None or getattr(self, "_term_cursor_on", None) is show:
            return
        self._term_cursor_on = show
        try:
            self._driver.write("\x1b[?25h\x1b[5 q" if show else "\x1b[?25l")
            self._driver.flush()
        except Exception:
            pass

    def sync_term_cursor(self) -> None:
        f = self.focused
        typing = isinstance(f, self.TEXT_WIDGETS) and not f.disabled and \
            not (isinstance(f, TextArea) and f.read_only)
        if typing:
            try:   # put the line where that box's cursor is
                self.cursor_position = f.cursor_screen_offset
            except Exception:
                pass
        self.term_cursor(typing)

    def on_descendant_focus(self) -> None:
        self.call_after_refresh(self.sync_term_cursor)

    def on_descendant_blur(self) -> None:
        self.call_after_refresh(self.sync_term_cursor)

    def on_screen_resume(self) -> None:
        self.call_after_refresh(self.sync_term_cursor)

    def notify(self, message, *args, **kw):
        return super().notify(keys(message), *args, **kw)

    def sync_tab_strips(self) -> None:
        """A row of tabs with a single tab in it is just noise: show the Editor / Output tab rows
        only once a second tab (a table, ER diagram, result set…) is open."""
        for sel in ("#work", "#results"):
            try:
                tc = self.query_one(sel, TabbedContent)
                strip = tc.query_one(ContentTabs)
            except Exception:
                continue
            want = tc.tab_count > 1
            if strip.display != want:
                strip.display = want

    def on_mount(self) -> None:
        self.sync_tab_strips()
        self.set_interval(0.25, self.sync_tab_strips)
        self.ansi_theme_dark = design.ANSI_DARK
        self.ansi_theme_light = design.ANSI_DARK
        self.register_theme(design.APP_THEME)
        self.theme = "sql-practice"
        self.editor.disabled = True
        self.query_one("#filetabs", Tabs).can_focus = False  # focus inside a hidden pane pulls it back to the front
        self.help_on = bool(prefs.get("help_panel", False)) and self.size.width >= 120
        self.query_one("#helppanel").display = self.help_on
        self.editor.soft_wrap = bool(prefs.get("soft_wrap", False))
        self.stop_on_error = bool(prefs.get("stop_on_error", False))
        self.set_interval(0.4, self.update_help)
        self.call_after_refresh(self.fit_edbar)
        self.query_one("#findbar").display = False
        self.show_editor(False)
        self.update_bars()
        self.update_tx()
        self.refresh_db_tree()
        self.restore = {}
        if self.start_file:
            if not self.start_file.exists():
                self.start_file.write_text(self.template(self.start_file))
            self.open_file(self.start_file)
        elif self.show_home and prefs.get("restore_session", True) and self.restore_files():
            pass
        else:
            self.query_one("#tree").focus()
        self.out.write(Text.assemble(("● ", design.GREEN),
                                     "Ready."))
        if self.show_home:
            self.action_home(first=True)

    # ---- session restore: the same files, tab and database as last time ----
    def save_session(self) -> None:
        try:
            prefs.load()["session"] = {
                "root": str(self.root), "files": [str(p) for p in self.open_files.values()],
                "current": str(self.current) if self.current else "", "conn": dbx.ACTIVE.get("id"),
                "db": self.db or ""}
            prefs.save()
        except Exception:
            pass

    def restore_files(self) -> bool:
        ses = prefs.get("session", {}) or {}
        if not ses or ses.get("root") != str(self.root):
            return False
        files = [Path(f) for f in ses.get("files", []) if Path(f).is_file()]
        if not files:
            return False
        self.restore = ses
        for f in files:
            self.open_file(f)
        cur = Path(ses.get("current") or "")
        if cur in files:
            self.open_file(cur)
        return True

    @property
    def editor(self) -> TextArea:
        return self.query_one("#editor", TextArea)

    @property
    def out(self) -> RichLog:
        return self.query_one("#output", RichLog)

    @property
    def files_tree(self) -> SqlTree:
        return self.query_one("#tree", SqlTree)

    def update_bars(self) -> None:
        icon = engines.ICONS[engines.engine(dbx.ACTIVE)] if not engines.is_mysql(dbx.ACTIVE) else "💻"
        self.query_one("#t-conn", Static).update(Text.assemble(("● ", design.GREEN), (f"{icon} {dbx.ACTIVE['name']}",
                                                                                       design.TEXT)))
        self.query_one("#t-db", Static).update(
            Text(self.db, style=f"bold {design.TEXT}") if self.db else
            Text(keys("no database — ⌥D picks one"), style=design.MUTED))
        if self.current:
            dirty = self.editor.text != self.saved_text
            mark = "  [yellow]● unsaved[/yellow]" if dirty else "  [green]✓ saved[/green]"
            self.query_one("#filebar", Static).update(f"📄 [b]{self.current.name}[/b]  [dim]{short(self.current.parent)}[/dim]{mark}")
            tid = self.tab_id_of(self.current)
            if tid:
                try:
                    self.query_one(f"#filetabs #{tid}", Tab).label = self.current.name + (" ●" if dirty else "")
                except Exception:
                    pass
        else:
            self.query_one("#filebar", Static).update("[dim]No file open[/dim]")

    def template(self, path: Path) -> str:
        return keys(f"-- {path.stem}\n-- Type your SQL here. Option+R to run, Option+S to save.\n\n")

    # ----- files -----
    def save_current(self) -> None:
        if self.current and self.editor.text != self.saved_text:
            self.current.write_text(self.editor.text)
            self.saved_text = self.editor.text
            self.update_bars()

    def tab_id_of(self, path: Path) -> str | None:
        return next((k for k, v in self.open_files.items() if v == path), None)

    def open_file(self, path: Path) -> None:
        path = Path(path)
        if path.suffix.lower() in (".sqlmodel", ".mwb"):
            import model
            model.open_model_file(self, str(path))
            return
        if path == self.current and not self.editor.disabled:
            self.query_one("#work", TabbedContent).active = "editor-tab"
            self.editor.focus()
            return
        self.save_current()
        try:
            text = path.read_text()
        except (OSError, UnicodeDecodeError) as e:
            self.notify(f"Can't open {path.name}: {e}", severity="error")
            return
        if self.current:
            self.view_state[self.current] = (self.editor.cursor_location, self.editor.scroll_offset)
        tabs = self.query_one("#filetabs", Tabs)
        tid = self.tab_id_of(path)
        self.switching = True
        if tid is None:
            self.tab_seq += 1
            tid = f"ft-{self.tab_seq}"
            self.open_files[tid] = path
            tabs.add_tab(Tab(path.name, id=tid))
        tabs.active = tid
        self.call_after_refresh(setattr, self, "switching", False)
        self.current = path
        self.saved_text = text
        self.query_one("#work", TabbedContent).active = "editor-tab"
        self.editor.disabled = False
        self.show_editor(True)
        self.editor.load_text(text)
        self.editor.focus()
        cursor, scroll = self.view_state.get(path, ((self.editor.document.line_count - 1, 0), None))
        self.editor.move_cursor(cursor)
        if scroll is not None:
            self.call_after_refresh(self.editor.scroll_to, scroll.x, scroll.y, animate=False)
        self.update_bars()
        if self.query_one("#findbar").display:
            self.count_matches()

    @on(Tabs.TabActivated, "#filetabs")
    def file_tab_clicked(self, event: Tabs.TabActivated) -> None:
        if self.switching or event.tab is None:
            return
        path = self.open_files.get(event.tab.id)
        if path and path != self.current:
            self.open_file(path)

    def close_file(self) -> None:
        """Close the current file's tab (the file is saved first)."""
        if not self.current:
            return
        self.save_current()
        tid = self.tab_id_of(self.current)
        ids = list(self.open_files)
        nxt = None
        if tid in ids:
            i = ids.index(tid)
            rest = ids[:i] + ids[i + 1:]
            nxt = rest[min(i, len(rest) - 1)] if rest else None
            self.open_files.pop(tid)
            self.view_state.pop(self.current, None)
            self.switching = True
            self.query_one("#filetabs", Tabs).remove_tab(tid)
            self.call_after_refresh(setattr, self, "switching", False)
        self.current = None
        if nxt:
            self.open_file(self.open_files[nxt])
        else:
            self.editor.load_text("")
            self.editor.disabled = True
            self.show_editor(False)
            self.update_bars()
            self.side_tree().focus()

    def action_next_file(self, step: int = 1) -> None:
        ids = list(self.open_files)
        if len(ids) < 2 or not self.current:
            return
        i = ids.index(self.tab_id_of(self.current))
        self.open_file(self.open_files[ids[(i + step) % len(ids)]])

    def action_prev_file(self) -> None:
        self.action_next_file(-1)

    # ----- find & replace -----
    def action_find(self) -> None:
        if not self.current:
            self.notify("Open a file first", severity="warning")
            return
        self.query_one("#work", TabbedContent).active = "editor-tab"
        bar = self.query_one("#findbar")
        bar.display = True
        f = self.query_one("#fd-find", Input)
        sel = self.editor.selected_text
        if sel and "\n" not in sel:
            f.value = sel
        f.focus()
        self.count_matches()

    def find_pattern(self):
        needle = self.query_one("#fd-find", Input).value
        if not needle:
            return None
        flags = 0 if self.query_one("#fd-case", Checkbox).value else re.I
        pat = needle if self.query_one("#fd-regex", Checkbox).value else re.escape(needle)
        if self.query_one("#fd-word", Checkbox).value:
            pat = rf"\b(?:{pat})\b"
        try:
            return re.compile(pat, flags)
        except re.error as e:
            self.query_one("#fd-count", Static).update(Text(f"bad pattern: {e.msg}", style="red"))
            return None

    def matches(self) -> list[tuple[int, int]]:
        pat = self.find_pattern()
        if not pat:
            return []
        return [(m.start(), m.end()) for m in pat.finditer(self.editor.text) if m.end() > m.start()]

    @on(Input.Changed, "#fd-find")
    @on(Checkbox.Changed, "#findbar Checkbox")
    def count_matches(self, current: int | None = None) -> None:
        if isinstance(current, (Input.Changed, Checkbox.Changed)):
            current = None
        ms = self.matches()
        box = self.query_one("#fd-count", Static)
        if not self.query_one("#fd-find", Input).value:
            box.update("")
        elif not ms and self.find_pattern() is not None:
            box.update(Text("no matches", style="red"))
        elif ms:
            box.update(Text(f"{current} of {len(ms)}" if current else f"{len(ms)} found", style="green"))

    def select_match(self, start: int, end: int) -> None:
        from textual.widgets.text_area import Selection
        doc = self.editor.document
        self.editor.selection = Selection(doc.get_location_from_index(start), doc.get_location_from_index(end))
        self.editor.scroll_cursor_visible(center=True)

    def go_match(self, forward: bool = True) -> bool:
        ms = self.matches()
        if not ms:
            self.count_matches()
            return False
        doc = self.editor.document
        sel = self.editor.selection
        a, b = sorted([doc.get_index_from_location(sel.start), doc.get_index_from_location(sel.end)])
        if forward:
            i = next((k for k, (s0, _) in enumerate(ms) if s0 >= b and (s0, _) != (a, b)), 0)
        else:
            i = next((k for k in range(len(ms) - 1, -1, -1) if ms[k][0] < a), len(ms) - 1)
        self.select_match(*ms[i])
        self.count_matches(i + 1)
        return True

    @on(Input.Submitted, "#fd-find")
    @on(Button.Pressed, "#fd-next")
    def action_find_next(self) -> None:
        if not self.query_one("#findbar").display:
            self.action_find()
            return
        self.go_match(True)

    @on(Button.Pressed, "#fd-prev")
    def find_prev(self) -> None:
        self.go_match(False)

    @on(Input.Submitted, "#fd-repl")
    @on(Button.Pressed, "#fd-one")
    def replace_one(self) -> None:
        pat = self.find_pattern()
        if not pat:
            return
        doc = self.editor.document
        sel = self.editor.selection
        a, b = sorted([doc.get_index_from_location(sel.start), doc.get_index_from_location(sel.end)])
        if (a, b) in self.matches():
            m = pat.fullmatch(self.editor.text, a, b)
            repl = self.query_one("#fd-repl", Input).value
            new = m.expand(repl) if m and self.query_one("#fd-regex", Checkbox).value else repl
            self.editor.replace(new, doc.get_location_from_index(a), doc.get_location_from_index(b))
            self.editor.move_cursor(doc.get_location_from_index(a + len(new)))
        self.go_match(True)

    @on(Button.Pressed, "#fd-all")
    def replace_all(self) -> None:
        pat = self.find_pattern()
        if not pat:
            return
        repl = self.query_one("#fd-repl", Input).value
        if not self.query_one("#fd-regex", Checkbox).value:
            repl = repl.replace("\\", "\\\\")
        text = self.editor.text
        new, n = pat.subn(repl, text)
        if not n:
            self.count_matches()
            return
        cur = self.editor.cursor_location
        end = self.editor.document.end
        self.editor.replace(new, (0, 0), end)   # one undo step (⌘Z / ctrl+z brings it back)
        self.editor.move_cursor(cur)
        self.query_one("#fd-count", Static).update(Text(f"replaced {n}", style="green"))

    @on(Button.Pressed, "#fd-close")
    def close_find(self) -> None:
        self.query_one("#findbar").display = False
        if not self.editor.disabled:
            self.editor.focus()

    def on_key(self, event) -> None:
        if event.key == "escape" and self.query_one("#findbar").display and self.focused and \
                self.focused.parent is self.query_one("#findbar"):
            event.stop()
            self.close_find()

    def set_root(self, folder: Path) -> None:
        self.root = folder
        self.files_tree.path = folder
        self.update_bars()

    @on(DirectoryTree.FileSelected)
    def file_clicked(self, event: DirectoryTree.FileSelected) -> None:
        self.open_file(Path(event.path))

    @on(TextArea.Changed, "#editor")
    def edited(self) -> None:
        self.update_bars()

    def target_dir(self) -> Path:
        node = self.files_tree.cursor_node
        if node and node.data:
            p = Path(node.data.path)
            return p if p.is_dir() else p.parent
        return self.root

    # ----- actions -----
    def action_save(self) -> None:
        if self.current:
            self.save_current()
            self.notify(f"Saved {self.current.name}", timeout=1.5)

    def side_tree(self):
        side = self.query_one("#sidebar", TabbedContent)
        return self.query_one("#dbtree" if side.active == "db-tab" else "#tree")

    def action_toggle_focus(self) -> None:
        t = self.side_tree()
        if t.has_focus and not self.editor.disabled:
            self.query_one("#work", TabbedContent).active = "editor-tab"
            self.editor.focus()
        else:
            t.focus()

    def action_toggle_sidebar(self) -> None:
        side = self.query_one("#sidebar", TabbedContent)
        side.active = "files-tab" if side.active == "db-tab" else "db-tab"
        self.side_tree().focus()

    def action_close_tab(self) -> None:
        work = self.query_one("#work", TabbedContent)
        if work.active and work.active != "editor-tab":
            self.close_pane(work.active)
        elif self.current:
            self.close_file()

    def action_new(self) -> None:
        where = self.target_dir()

        def made(name: str | None) -> None:
            if not name:
                return
            if name.endswith("/"):
                folder = where / name.rstrip("/")
                folder.mkdir(parents=True, exist_ok=True)
                self.files_tree.reload()
                self.notify(f"Folder {folder.name} created")
                return
            if not name.lower().endswith(".sql"):
                name += ".sql"
            path = where / name
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(self.template(path))
            self.files_tree.reload()
            self.open_file(path)

        self.push_screen(NameScreen(where), made)

    def action_open(self) -> None:
        def chosen(kind: str | None) -> None:
            if kind == "home":
                HOME_SQL.mkdir(exist_ok=True)
                self.set_root(HOME_SQL)
            elif kind:
                self.finder_pick(kind)

        self.push_screen(OpenScreen(), chosen)

    def finder(self, kind: str, callback, prompt: str = "", default_name: str = "") -> None:
        """Show a Finder dialog (kind: folder | file | save); callback(path) on the UI thread."""
        self._finder_worker(kind, callback, prompt, default_name)

    @work(thread=True, exclusive=True, group="finder")
    def _finder_worker(self, kind, callback, prompt, default_name) -> None:
        loc = f"default location (POSIX file {as_str(str(self.root))})"
        p = as_str(prompt or "Choose")
        if kind == "folder":
            pick = f"choose folder with prompt {p} {loc}"
        elif kind == "save":
            pick = f"choose file name with prompt {p} default name {as_str(default_name)} {loc}"
        else:
            pick = f"choose file with prompt {p} {loc}"
        res = osascript(
            "tell application (path to frontmost application as text)\n"
            "activate\n"
            f"POSIX path of ({pick})\n"
            "end tell"
        )
        if res:
            self.call_from_thread(callback, res)

    @work(thread=True, exclusive=True, group="finder")
    def finder_pick(self, kind: str) -> None:
        loc = f"default location (POSIX file {as_str(str(self.root))})"
        if kind == "folder":
            pick = f'choose folder with prompt "Choose a folder for SQL practice" {loc}'
        else:
            pick = f'choose file with prompt "Choose a .sql file" {loc}'
        # Ask the app that owns this terminal (Terminal, iTerm, JDK…) to show the
        # Finder dialog, so focus comes back to it when the dialog closes.
        res = osascript(
            "tell application (path to frontmost application as text)\n"
            "activate\n"
            f"POSIX path of ({pick})\n"
            "end tell"
        )
        if not res:
            return
        p = Path(res).resolve()
        if p.is_dir():
            self.call_from_thread(self.set_root, p)
        else:
            def go() -> None:
                if not (p.parent == self.root or self.root in p.parents):
                    self.set_root(p.parent)
                self.open_file(p)
            self.call_from_thread(go)

    def action_database(self) -> None:
        if not engines.is_mysql(dbx.ACTIVE):
            self.generic_database_picker()
            return
        try:
            dbs = [d for d in dbx.databases() if d not in SYSTEM_DBS]
        except Exception as e:
            self.notify(f"Can't reach MySQL: {err_text(e)}\nCheck ⌥K Connections.", severity="error", timeout=10)
            return

        def chosen(name: str | None) -> None:
            if not name:
                return
            if name not in dbs:
                try:
                    dbx.execute(f"CREATE DATABASE IF NOT EXISTS {dbx.q(name)}")
                except Exception as e:
                    self.notify(err_text(e), severity="error")
                    return
                self.notify(f"Database {name} created")
            self.set_db(name)

        self.push_screen(DbScreen(dbs, self.db), chosen)

    def generic_database_picker(self) -> None:
        p = dbx.ACTIVE
        if engines.engine(p) == "sqlite":
            self.notify("A SQLite connection is one file = one database. Use Home to open another file.")
            return
        try:
            with engines.open_conn(p, dbx.password(), self.db or None) as c:
                dbs = engines.databases(c)
        except Exception as e:
            self.notify(engines.error_text(e), severity="error", timeout=10)
            return

        def chosen(name: str | None) -> None:
            if not name:
                return
            if name not in dbs:
                try:
                    with engines.open_conn(p, dbx.password(), self.db or None) as c, c.cursor() as cur:
                        cur.execute(f"CREATE DATABASE {engines.quote(engines.engine(p), name)}")
                except Exception as e:
                    self.notify(engines.error_text(e), severity="error")
                    return
                self.notify(f"Database {name} created")
            self.set_db(name)
        self.push_screen(DbScreen(dbs, self.db), chosen)

    def need_mysql(self, what: str) -> bool:
        """MySQL-only tools explain themselves on other engines instead of failing."""
        if engines.is_mysql(dbx.ACTIVE):
            return True
        self.notify(f"{what} works on MySQL connections — {dbx.ACTIVE['name']} is {engines.label(dbx.ACTIVE)}. "
                    "The editor, results, editing, export, history and the sidebar work here.",
                    severity="warning", timeout=8)
        return False

    # ================= running SQL =================
    def cursor_offset(self) -> int:
        row, col = self.editor.cursor_location
        lines = self.editor.text.split("\n")
        return sum(len(x) + 1 for x in lines[:row]) + col

    def action_run(self) -> None:
        if not self.current:
            self.notify("Open or create a file first (⌥N)", severity="warning")
            return
        self.save_current()
        sel = self.editor.selected_text
        if sel.strip():
            start = min(self.editor.selection.start, self.editor.selection.end)
            self.start_run(sel, "selection", start[0])
        else:
            self.start_run(self.editor.text, self.current.name, 0)

    def action_run_statement(self) -> None:
        if not self.current:
            return
        self.save_current()
        stmt = et.statement_at(self.editor.text, self.cursor_offset())
        if not stmt:
            self.notify("No statement at the cursor", severity="warning")
            return
        self.start_run(stmt, "statement at cursor", None)

    def start_run(self, sql: str, what: str, base_line: int | None, as_text: bool = False,
                  run_new: bool = False, checked: bool = False, snap: str | None = None) -> None:
        if self.run_conn_id is not None:
            self.notify("Still running — press ■ Stop first", severity="warning")
            return
        if not checked and prefs.get("safety", True):
            risky = []
            for _a, _b, stmt in et.split_sql(sql):
                why = snapshot.danger(stmt)
                if why:
                    risky.append((why, et.first_line(stmt, 70)))
            if risky:
                self.ask_risky(risky, lambda snap_db: self.start_run(sql, what, base_line, as_text, run_new,
                                                                    True, snap_db))
                return
        self.stop_requested = False
        self.query_one("#b-stop", Button).disabled = False
        self.query_one("#b-stop", Button).display = True
        self.set_status(Text("⏳ running…", style="yellow"))
        self.run_sql(sql, what, base_line, self.query_one("#limit", Select).value, as_text, run_new, snap)

    def ask_risky(self, risky: list, go) -> None:
        """Ask before a statement that wipes or changes a lot; offer a snapshot first."""
        from editor_tools import PickScreen
        lines = "\n".join(f"  ⚠ {why}\n     {first}" for why, first in risky[:4])
        mysql = engines.is_mysql(dbx.ACTIVE) and bool(self.db)
        opts = []
        if mysql:
            opts.append(("snap", f"📸 Take a snapshot of {self.db} first, then run  (undo later: 🛟 Snapshots)"))
        opts += [("run", "▶ Run it anyway"), ("off", "▶ Run, and stop asking (turn safety checks off)"),
                 ("cancel", "✕ Cancel")]

        def picked(k) -> None:
            if k == "snap":
                go(self.db)
            elif k == "run":
                go(None)
            elif k == "off":
                prefs.set("safety", False)
                self.notify("Safety checks are off — turn them back on in ☰ More ▸ Settings")
                go(None)
        self.push_screen(PickScreen(f"This will change a lot at once:\n{lines}\n\nWhat now?", opts), picked)

    def action_practice(self) -> None:
        """Open/close practice mode: exercises on the lab database, checked automatically."""
        import practice
        panel = self.query_one("#practice", PracticePanel)
        if panel.display:
            panel.display = False
            return
        self.notify("🎓 Opening practice…", timeout=2)

        def ready() -> None:
            if practice.on_sqlite():
                if dbx.ACTIVE.get("id") != practice.LAB_ID:
                    self.switch_connection(practice.lab_profile(), "")
                    self.notify("Practice uses the built-in SQLite lab (no server needed). ⌥K switches back.",
                                timeout=8)
            else:
                self.set_db(practice.LAB)
            f = self.root / "practice.sql"
            if not f.exists():
                f.write_text("-- 🎓 Practice: write each answer here, put the cursor in it, press F2 to check.\n"
                             "-- ⌥↵ runs just the statement at the cursor so you can look at the result first.\n\n")
                self.query_one("#tree").reload()
            self.open_file(f)
            self.help_on = False
            self.query_one("#helppanel").display = False
            panel.display = True
            self.editor.focus()

        def prepare() -> None:
            try:
                if not practice.lab_exists():
                    practice.reset_lab()
            except Exception as e:
                if practice.on_sqlite():
                    self.call_from_thread(self.notify, f"Can't make the practice database: {err_text(e)}",
                                          severity="error", timeout=12)
                    return
                dbx.use(practice.lab_profile())      # MySQL unreachable: fall back to the SQLite lab
                try:
                    practice.reset_lab()
                except Exception as e2:
                    self.call_from_thread(self.notify, f"Can't make the practice database: {err_text(e2)}",
                                          severity="error", timeout=12)
                    return
            self.call_from_thread(ready)
        self.run_worker(prepare, thread=True, group="practice-open")

    def action_show_keys(self) -> None:
        import shortcuts
        self.push_screen(shortcuts.KeysScreen())

    def action_lessons(self) -> None:
        """Open practice in course mode and show the lesson of the current exercise."""
        import course
        panel = self.query_one("#practice", PracticePanel)
        if panel.display:
            if panel.mode != "course":
                panel.mode = "course"
                prefs.set("practice_mode", "course")
                panel.show_mode()
            panel.lesson()
            return
        prefs.set("practice_mode", "course")
        self.action_practice()
        self.push_screen(course.LessonScreen(course.LESSONS[0][0] if not any(
            course.is_done(e) for e in course.COURSE_IDS) else course.LESSON_OF.get(
            next((e for e in course.COURSE_IDS if not course.is_done(e)), "b0"), "l1")))

    def action_tutor(self) -> None:
        import ai_tutor
        self.push_screen(ai_tutor.TutorScreen(ai_tutor.context_for(self)))

    def action_explain_query(self) -> None:
        import explain_query
        if not self.current:
            self.notify(keys("Open a file and put the cursor in a statement first (⌥N)."), severity="warning")
            return
        sel = self.editor.selected_text
        sql = sel if sel.strip() else et.statement_at(self.editor.text, self.cursor_offset())
        self.push_screen(explain_query.ExplainQueryScreen(sql or "", engines.engine(dbx.ACTIVE)))

    def action_practice_check(self) -> None:
        panel = self.query_one("#practice", PracticePanel)
        if panel.display:
            panel.check_now()
        else:
            self.notify("F2 checks a practice answer — open practice with ⌥P first")

    def action_run_new(self) -> None:
        """Run the file, skipping statements that already ran OK (CREATE, INSERT… done before)."""
        if not self.current:
            self.notify("Open or create a file first (⌥N)", severity="warning")
            return
        self.save_current()
        self.start_run(self.editor.text, f"{self.current.name} (new statements only)", 0, run_new=True)

    READ_ONLY = re.compile(r"\s*(SELECT|SHOW|DESC|DESCRIBE|EXPLAIN|WITH|USE|SET|HELP|TABLE|VALUES)\b", re.I)

    def fingerprint(self, stmt: str) -> str:
        return f"{dbx.ACTIVE.get('id')}|{self.db}|" + " ".join(et.strip_leading_comments(stmt).split()).lower()

    @on(Button.Pressed, "#b-run")
    def _b_run(self) -> None:
        self.action_run()

    @on(Button.Pressed, "#b-stmt")
    def _b_stmt(self) -> None:
        self.action_run_statement()

    @on(Button.Pressed, "#b-format")
    def _b_format(self) -> None:
        self.action_format_sql()

    @on(Button.Pressed, "#b-explain")
    def _b_explain(self) -> None:
        self.action_explain()

    @on(Button.Pressed, "#b-new")
    def _b_new(self) -> None:
        self.action_run_new()

    @on(Button.Pressed, "#b-practice")
    def _b_practice(self) -> None:
        self.action_practice()

    @on(Button.Pressed, "#b-stop")
    def action_stop_query(self) -> None:
        cid = self.run_conn_id
        if cid is None:
            return
        self.stop_requested = True
        try:
            if not engines.is_mysql(dbx.ACTIVE):
                if self.sess is not None:
                    self.sess.cancel()
                self.set_status(Text("■ stopping…", style="red"))
                return
            dbx.execute(f"KILL QUERY {int(cid)}")
            self.set_status(Text("■ stopping…", style="red"))
        except Exception as e:
            self.notify(err_text(e), severity="error")

    # ----- the session connection -----
    def session_conn(self, msgs: list) -> "object":
        """The kept-open connection (worker thread only). Reopens it if MySQL dropped it."""
        c = self.sess
        if c is not None:
            try:
                c.ping(reconnect=False)
            except Exception:
                if self.in_tx:
                    msgs.append(Text("⚠ The connection to the server was lost, so the server rolled back the open "
                                     "transaction. Reconnected.", style=f"bold {design.RED}"))
                else:
                    msgs.append(Text("↻ Reconnected (the old connection had closed).", style=design.MUTED))
                try:
                    c.close()
                except Exception:
                    pass
                self.sess = c = None
                self.in_tx = False
        opener = cx.open_connection if engines.is_mysql(dbx.ACTIVE) else engines.open_conn
        if c is None:
            try:
                c = opener(dbx.ACTIVE, dbx.password(), self.db or None)
            except Exception as e:
                if not (self.db and self.missing_db_error(e)):
                    raise
                self.forget_db(msgs)
                c = opener(dbx.ACTIVE, dbx.password(), None)
            c.autocommit(self.autocommit)
            self.sess, self.sess_db = c, self.db or None
        elif self.db and self.db != self.sess_db:
            try:
                c.select_db(self.db)
                self.sess_db = self.db
            except Exception as e:
                if not self.missing_db_error(e):
                    raise
                self.forget_db(msgs)
        return c

    @staticmethod
    def missing_db_error(e) -> bool:
        t = str(e)
        return (getattr(e, "args", None) and e.args[0] in (1049, 911)) or "Unknown database" in t or \
            ("database" in t and "does not exist" in t)

    def forget_db(self, msgs: list) -> None:
        """The chosen database was dropped: carry on with none, instead of failing every run."""
        msgs.append(Text(f"⚠ The database '{self.db}' no longer exists (it was dropped), so no database is "
                         f"selected now. Pick one with ⌥D, or run USE name;", style=f"bold {design.ORANGE}"))
        self.db, self.sess_db = "", None
        self.db_changed = True

    def close_session(self) -> None:
        c, self.sess = self.sess, None
        self.in_tx = False
        self.sess_db = None
        if c is not None:
            try:
                c.close()          # an open transaction is rolled back by MySQL
            except Exception:
                pass

    STATS_SQL = ("SELECT ROWS_SENT, ROWS_EXAMINED, ROWS_AFFECTED, CREATED_TMP_TABLES, CREATED_TMP_DISK_TABLES, "
                 "SELECT_FULL_JOIN, SELECT_SCAN, SELECT_RANGE, SORT_ROWS, SORT_MERGE_PASSES, NO_INDEX_USED, "
                 "NO_GOOD_INDEX_USED, TIMER_WAIT, LOCK_TIME, MAX_TOTAL_MEMORY, WARNINGS, ERRORS "
                 "FROM performance_schema.events_statements_history WHERE THREAD_ID = PS_CURRENT_THREAD_ID() "
                 "AND SQL_TEXT NOT LIKE 'SHOW WARNINGS%' ORDER BY EVENT_ID DESC LIMIT 1")
    STATS_KEYS = ["rows_sent", "rows_examined", "rows_affected", "tmp_tables", "tmp_disk_tables", "full_join",
                  "full_scan", "range_select", "sort_rows", "sort_merge_passes", "no_index_used",
                  "no_good_index_used", "timer_ps", "lock_ps", "memory", "warnings", "errors"]

    def statement_stats(self, c) -> dict | None:
        """What MySQL measured for the statement just run (performance_schema)."""
        try:
            with c.cursor() as cur:
                cur.execute(self.STATS_SQL)
                row = cur.fetchone()
            return dict(zip(self.STATS_KEYS, row)) if row else None
        except Exception:
            return None

    @work(thread=True, exclusive=True, group="run")
    def run_sql(self, sql: str, what: str, base_line: int | None, limit: int, as_text: bool = False,
                run_new: bool = False, snap: str | None = None) -> None:
        import pymysql
        msgs: list[Text] = []
        file_key = str(self.current) if self.current else ""
        ran_ok = prefs.get("ran_ok", {})
        done_before = set(ran_ok.get(file_key, [])) if file_key else set()
        skipped = 0
        sets: list[tuple] = []
        errors = 0
        new_db = None
        t0 = time.time()
        stmts = et.split_sql(sql)
        generic = not engines.is_mysql(dbx.ACTIVE)
        try:
            c = self.session_conn(msgs)
        except Exception as e:
            msgs.append(Text(f"Can't connect: {err_text(e)}\nCheck ⌥K Connections.", style="bold red"))
            self.call_from_thread(self.show_results, msgs, sets, what, time.time() - t0, 1, None)
            return
        if snap:
            try:
                path = snapshot.take(snap, "before " + et.first_line(sql, 30))
                msgs.append(Text(f"📸 Snapshot of {snap} saved ({snapshot.describe(path)}). Undo everything below "
                                 f"with ☰ More ▸ 🛟 Snapshots.", style=design.TEAL))
            except Exception as e:
                msgs.append(Text(f"✗ Snapshot failed, so nothing was run: {e}", style="bold red"))
                self.call_from_thread(self.show_results, msgs, sets, what, time.time() - t0, 1, None)
                return
        self.run_conn_id = c.thread_id()
        try:
            for a, _b, stmt in stmts:
                fp = self.fingerprint(stmt)
                if run_new and fp in done_before and not self.READ_ONLY.match(et.strip_leading_comments(stmt)):
                    skipped += 1
                    msgs.append(Text("⤼ skipped (already ran OK): " + et.first_line(stmt, 100), style=design.MUTED))
                    continue
                if self.stop_requested:
                    msgs.append(Text("■ Stopped — the remaining statements were not run.", style="bold red"))
                    break
                body = a + len(sql[a:]) - len(sql[a:].lstrip())
                line = base_line + sql[:body].count("\n") + 1 if base_line is not None else None
                msgs.append(Text(""))
                msgs.append(Text("› " + et.first_line(stmt, 140), style=f"bold {design.BLUE}"))
                ts = time.time()
                try:
                    with c.cursor() as cur:
                        affected = cur.execute(stmt)
                        got_set = False
                        while True:
                            if cur.description:
                                got_set = True
                                headers = [d[0] for d in cur.description]
                                res = getattr(cur, "_result", None)
                                fields = list(res.fields) if res else []
                                rows = cur.fetchall()
                                total = len(rows)
                                shown = rows if not limit else rows[:limit]
                                if as_text:
                                    msgs.extend(et.text_table(headers, shown, total))
                                else:
                                    if generic:
                                        try:
                                            edit, why = engines.edit_target(c, stmt, headers)
                                        except Exception:
                                            edit, why = None, "read-only"
                                    else:
                                        edit, why = et.edit_target(fields, dbx.primary_key)
                                    sets.append([stmt, headers, shown, total, (time.time() - ts) * 1000, edit, why,
                                                 None])
                                    msgs.append(Text(f"✓ {total} row(s) in set → Result {len(sets)}"
                                                     f" ({(time.time() - ts) * 1000:.0f} ms)", style="green"))
                            if not cur.nextset():
                                break
                        ms = (time.time() - ts) * 1000
                        if not got_set:
                            msgs.append(Text(f"✓ OK, {affected} row(s) affected ({ms:.0f} ms)", style="green"))
                        warn = c._result.warning_count if c._result else 0
                        if warn:
                            cur.execute("SHOW WARNINGS")
                            for lvl, code, msg in cur.fetchall():
                                msgs.append(Text(f"  ⚠ {lvl} {code}: {msg}", style="yellow"))
                    stats = None if generic else self.statement_stats(c)
                    if stats:
                        msgs.append(et.stats_line(stats))
                        for st in sets:
                            if st[0] is stmt and st[7] is None:
                                st[7] = stats
                    et.add_history(dbx.ACTIVE["name"], self.db, stmt, True, ms,
                                   total if got_set else affected,
                                   (stats or {}).get("rows_examined") if stats else None)
                    if file_key and not self.READ_ONLY.match(et.strip_leading_comments(stmt)):
                        done_before.add(fp)
                    m = re.match(r"USE\s+`?([^`;\s]+)`?", et.strip_leading_comments(stmt), re.I)
                    if m:
                        new_db = m.group(1)
                        self.db = self.sess_db = new_db
                    m = re.match(r"DROP\s+(?:DATABASE|SCHEMA)\s+(?:IF\s+EXISTS\s+)?[`\"\[]?([^`\"\];\s]+)",
                                 et.strip_leading_comments(stmt), re.I)
                    if m and self.db and m.group(1).lower() == self.db.lower():
                        msgs.append(Text(f"ⓘ You dropped the database you were in, so none is selected now. "
                                         f"Pick one with ⌥D, or run USE name;", style=design.MUTED))
                        self.db, self.sess_db = "", None
                        self.db_changed = True
                except Exception as e:
                    if not generic and not isinstance(e, pymysql.err.MySQLError):
                        raise
                    errors += 1
                    self.last_error_text = f"{stmt.strip()[:400]}\n→ {engines.error_text(e) if generic else e}"
                    ms = (time.time() - ts) * 1000
                    where = f" (line {line})" if line else ""
                    if generic:
                        text = engines.error_text(e)
                        if self.stop_requested or "interrupted" in text or "canceling statement" in text:
                            msgs.append(Text("■ Stopped by you (query interrupted)", style="bold red"))
                        else:
                            msgs.append(Text(text.replace("ERROR", f"ERROR{where}", 1) if where else text,
                                             style="bold red"))
                            if prefs.get("coach", True):
                                try:
                                    hints = coach.explain_other(engines.engine(dbx.ACTIVE), e, stmt,
                                                                self.sql_schema, self.db)
                                except Exception:
                                    hints = []
                                for i, h in enumerate(hints):
                                    msgs.append(Text(("💡 " if i == 0 else "   ") + keys(h), style=design.YELLOW))
                    elif e.args and e.args[0] == 1317:
                        msgs.append(Text("■ Stopped by you (query interrupted)", style="bold red"))
                    else:
                        msgs.append(Text(f"ERROR {e.args[0]}{where}: {e.args[1] if len(e.args) > 1 else e}",
                                         style="bold red"))
                        if prefs.get("coach", True):
                            try:
                                hints = coach.explain(e.args[0], str(e.args[1]) if len(e.args) > 1 else str(e),
                                                      stmt, self.sql_schema, self.db)
                            except Exception:
                                hints = []
                            for i, h in enumerate(hints):
                                msgs.append(Text(("💡 " if i == 0 else "   ") + keys(h), style=design.YELLOW))
                    et.add_history(dbx.ACTIVE["name"], self.db, stmt, False, ms, None)
                    if not c.open:
                        self.sess = None
                        break
                    if self.stop_on_error and len(stmts) > 1:
                        msgs.append(Text("⛔ Stop on error is on — the remaining statements were not run.",
                                         style=f"bold {design.RED}"))
                        break
        finally:
            self.run_conn_id = None
            try:
                self.in_tx = bool(c.open and c.server_status & 1)   # SERVER_STATUS_IN_TRANS
                self.autocommit = bool(c.get_autocommit()) if c.open else self.autocommit
            except Exception:
                pass
        if file_key:
            ran_ok[file_key] = sorted(done_before)[-400:]
            prefs.load()["ran_ok"] = ran_ok
            prefs.save()
        if skipped:
            msgs.append(Text(""))
            msgs.append(Text(f"⤼ {skipped} statement(s) skipped because they already ran OK. ⌥R runs everything.",
                             style=design.MUTED))
        if self.in_tx:
            msgs.append(Text(""))
            msgs.append(Text("● A transaction is open: your changes are not saved yet. "
                             "Press ✓ Commit to keep them or ↶ Rollback to undo them.",
                             style=f"bold {design.ORANGE}"))
        self.call_from_thread(self.show_results, msgs, [tuple(x) for x in sets], what, time.time() - t0, errors,
                              new_db)

    # ----- the ☰ More menu (Workbench's Run menu) -----
    @on(Button.Pressed, "#b-more")
    def action_more(self) -> None:
        on_ = lambda flag: "☑" if flag else "☐"  # noqa: E731
        limit = self.query_one("#limit", Select).value
        items = [
            ("§run", "Run"),
            ("run_new", "⤼ Run new statements only (skip ones that already worked)   ⇧⌥R"),
            ("as_text", "▤ Run — results as text (like the mysql client)"),
            ("autocommit", f"{on_(self.autocommit)} Auto-commit (save every change at once)"),
            ("stop_err", f"{on_(self.stop_on_error)} Stop on error (don't run the rest after a failing statement)"),
            ("limit", f"≡ Rows shown per result: {limit or 'all'}"),
            ("forget", "⟲ Forget what ran OK in this file (Run new runs everything again)"),
            ("§speed", "Explain & speed"),
            ("visual", "◇ Visual Explain with verdict   ⌥E"),
            ("visual_an", "◇ Visual Explain Analyze (runs the SELECT, real numbers)"),
            ("timeline", "⏱ Timeline — compare runs of the same query (before / after an index)"),
            ("§learn", "Learn"),
            ("practice", "🎓 Course & interview practice, checked automatically   ⌥P"),
            ("lessons", "📖 Lessons (SQL from zero)"),
            ("progress", "📊 My progress and streak"),
            ("explain_query", "🧭 What does this query do? (plain English)   ⇧⌥E"),
            ("tutor", "💬 AI tutor — explains, never gives the answer   ⌥I"),
            ("coach", f"{on_(prefs.get('coach', True))} 💡 Explain errors in plain English"),
            ("help", f"{on_(self.help_on)} 📖 Context help panel   F1"),
            ("§safe", "Safety"),
            ("snapshots", "🛟 Snapshots — save a database, go back to it later"),
            ("safety", f"{on_(prefs.get('safety', True))} Ask before DELETE/UPDATE without WHERE, DROP, TRUNCATE"),
            ("§tools", "Tools"),
            ("history", "🕘 Query history   ⌥H"),
            ("snippets", "✂ Snippets (type a name + Tab in the editor)"),
            ("fill", "🎲 Fill a table with sample data…"),
            ("search", "🔍 Search database objects   F6"),
            ("search_data", "🔎 Search table data (values inside rows)"),
            ("scripting", "🐍 Scripting shell (Python)"),
            ("plugins", "🧩 Plugins…"),
            ("§look", "Editor & look"),
            ("theme", f"🎨 Theme: {design.THEMES[design.THEME_NAME][0]}"),
            ("wrap", f"{on_(self.editor.soft_wrap)} Soft wrap long lines"),
            ("hidden", f"{on_(self.editor.show_hidden)} Show hidden characters (· spaces, ¶ line ends)"),
            ("restore", f"{on_(prefs.get('restore_session', True))} Reopen my files and database next time"),
            ("keys", "⌨ Keyboard shortcuts"),
        ]

        def picked(k) -> None:
            if k == "run_new":
                self.action_run_new()
            elif k == "autocommit":
                self.action_toggle_autocommit()
            elif k == "as_text":
                self.action_run_as_text()
            elif k == "stop_err":
                self.stop_on_error = not self.stop_on_error
                prefs.set("stop_on_error", self.stop_on_error)
                self.notify("Stop on error: " + ("ON — a failing statement stops the script" if self.stop_on_error
                                                 else "OFF — the remaining statements still run"))
            elif k == "limit":
                def set_limit(v) -> None:
                    if v is not None:
                        self.query_one("#limit", Select).value = int(v)
                self.push_screen(et.PickScreen("Show how many rows per result?",
                                               [("100", "100 rows"), ("1000", "1000 rows"), ("10000", "10000 rows"),
                                                ("0", "All rows")]), set_limit)
            elif k == "forget":
                if self.current:
                    prefs.load().get("ran_ok", {}).pop(str(self.current), None)
                    prefs.save()
                    self.notify(f"Forgot what ran in {self.current.name}")
            elif k == "visual":
                self.action_explain()
            elif k == "visual_an":
                self.action_explain(analyze=True)
            elif k == "timeline":
                import timeline
                old = self.query("#timeline-pane")
                if old:
                    old.first().load()
                    self.query_one("#work", TabbedContent).active = "timeline-pane"
                else:
                    self.run_worker(self._open_pane(timeline.TimelinePane()))
            elif k == "practice":
                self.action_practice()
            elif k == "lessons":
                self.action_lessons()
            elif k == "progress":
                import course
                self.push_screen(course.ProgressScreen())
            elif k == "explain_query":
                self.action_explain_query()
            elif k == "tutor":
                self.action_tutor()
            elif k == "coach":
                prefs.set("coach", not prefs.get("coach", True))
                self.notify("Error explanations " + ("on" if prefs.get("coach") else "off"))
            elif k == "help":
                self.action_toggle_help()
            elif k == "snapshots":
                snapshot.open_menu(self)
            elif k == "safety":
                prefs.set("safety", not prefs.get("safety", True))
                self.notify("Safety checks " + ("on" if prefs.get("safety") else "off"))
            elif k == "history":
                self.action_history()
            elif k == "snippets":
                import snippets
                snippets.menu(self)
            elif k == "fill":
                self.pick_table_to_fill()
            elif k == "search":
                self.action_search_objects()
            elif k == "search_data":
                self.open_data_search()
            elif k == "scripting":
                self.post_db_node(("scripting",))
            elif k == "plugins":
                self.post_db_node(("plugins",))
            elif k == "theme":
                self.pick_theme()
            elif k == "wrap":
                self.editor.soft_wrap = not self.editor.soft_wrap
                prefs.set("soft_wrap", self.editor.soft_wrap)
            elif k == "hidden":
                self.editor.show_hidden = not self.editor.show_hidden
            elif k == "restore":
                prefs.set("restore_session", not prefs.get("restore_session", True))
            elif k == "keys":
                import shortcuts
                self.push_screen(shortcuts.KeysScreen())
        self.push_screen(et.PickScreen("☰ More — every tool and setting", items), picked)

    def pick_table_to_fill(self) -> None:
        if not self.need_mysql("Sample data"):
            return
        if not self.db:
            self.notify("Pick a database first (⌥D)", severity="warning")
            return
        import datagen
        tabs = [t for t, ty in dbx.tables(self.db) if ty == "BASE TABLE"]
        if not tabs:
            self.notify(f"{self.db} has no tables yet", severity="warning")
            return
        self.push_screen(et.PickScreen(f"Fill which table of {self.db}?", [(t, f"▦ {t}") for t in tabs]),
                         lambda t: t and datagen.ask(self, self.db, t))

    def pick_theme(self) -> None:
        def chosen(k) -> None:
            if k and k != design.THEME_NAME:
                prefs.set("theme", k)
                self.notify(f"Theme set to {design.THEMES[k][0]}. It applies the next time you start sql "
                            f"(⌥Q, then run sql again).", timeout=10)
        self.push_screen(et.PickScreen("Theme (all dark) — applies when sql starts",
                                       [(k, ("● " if k == design.THEME_NAME else "  ") + v[0])
                                        for k, v in design.THEMES.items()]), chosen)

    def action_run_as_text(self) -> None:
        if not self.current:
            self.notify("Open or create a file first (⌥N)", severity="warning")
            return
        self.save_current()
        sel = self.editor.selected_text
        if sel.strip():
            start = min(self.editor.selection.start, self.editor.selection.end)
            self.start_run(sel, "selection (as text)", start[0], as_text=True)
        else:
            self.start_run(self.editor.text, self.current.name + " (as text)", 0, as_text=True)

    # ----- context help -----
    def action_toggle_help(self) -> None:
        self.help_on = not self.help_on
        prefs.set("help_panel", self.help_on)
        self.query_one("#helppanel").display = self.help_on
        self.help_last = ()
        if self.help_on:
            self.update_help()

    @on(Button.Pressed, "#help-close")
    def _help_close(self) -> None:
        self.action_toggle_help()

    def update_help(self) -> None:
        if not self.help_on or not self.current:
            return
        import context_help as ch
        try:   # the timer can fire while the app is shutting down and widgets are gone
            ed = self.editor
            if ed.disabled:
                return
            row, col = ed.cursor_location
            text = ed.text
        except Exception:
            return
        cands = ch.words_at(text, row, col)
        key = tuple(cands)
        if key == self.help_last:
            return
        self.help_last = key
        self.help_worker(cands)

    @work(thread=True, exclusive=True, group="help")
    def help_worker(self, cands: list[str]) -> None:
        import context_help as ch
        shown, plain, ref = self.help_index.lookup(dbx, cands)
        text = ch.render(shown, plain, ref)
        self.call_from_thread(self.query_one("#help-body", Static).update, text)

    def open_data_search(self, database: str | None = None, table: str | None = None) -> None:
        if not self.need_mysql("Search table data"):
            return
        from datasearch import DataSearchPane

        async def go() -> None:
            work = self.query_one("#work", TabbedContent)
            if work.query("#datasearch-pane"):
                await work.remove_pane("datasearch-pane")
            await self._open_pane(DataSearchPane(database or self.db, table))
        self.run_worker(go())

    def action_search_objects(self) -> None:
        if not self.need_mysql("Object search"):
            return
        from objsearch import SearchScreen

        def opened(hit) -> None:
            if not hit:
                return
            kind, database, name = hit
            if kind in ("table", "column"):
                self.open_table(database, name.split(".")[0])
            elif kind == "view":
                self.run_worker(self._open_pane(ObjectPane(database, "VIEW", name)))
            else:
                self.run_worker(self._open_pane(ObjectPane(database, kind, name)))
        self.push_screen(SearchScreen(), opened)

    # ----- previous / next command (from history) -----
    def action_prev_command(self, step: int = 1) -> None:
        if not self.current or self.editor.disabled:
            return
        hist = et.load_history()
        if not hist:
            self.notify("No history yet", severity="warning")
            return
        self.hist_pos = max(-1, min(len(hist) - 1, self.hist_pos + step))
        ed = self.editor
        if self.hist_pos < 0:
            return
        sql = hist[self.hist_pos]["sql"].rstrip().rstrip(";") + ";"
        span = et.statement_span(ed.text, self.cursor_offset())
        if span:
            a, b = span
            ed.replace(sql, ed.document.get_location_from_index(a), ed.document.get_location_from_index(b))
        else:
            ed.insert(sql)
        self.notify(f"History {self.hist_pos + 1} of {len(hist)}", timeout=2)

    def action_next_command(self) -> None:
        self.action_prev_command(-1)

    # ----- transactions -----
    def update_tx(self) -> None:
        tx = self.query_one("#t-tx", Static)
        if self.in_tx:
            tx.update(Text(" TX OPEN ", style=f"bold {design.ON_ACCENT} on {design.ORANGE}"))
            tx.tooltip = "A transaction is open: changes are not saved until ✓ Commit (↶ Rollback undoes them)."
        elif self.autocommit:
            tx.update("")
            tx.tooltip = None
        else:
            tx.update(Text(" AUTO-COMMIT OFF ", style=f"bold {design.YELLOW} on #3A3220"))
            tx.tooltip = "Auto-commit is off: your next change starts a transaction; press ✓ Commit to save."
        try:
            b = self.query_one("#b-auto", Button)
        except Exception:
            return
        lvl = getattr(self, "edbar_level", 0)
        b.label = (("☑ " if self.autocommit else "☐ ") + self.AUTO_LABELS[min(lvl, 3)]).strip()
        self.query_one("#b-commit", Button).disabled = not self.in_tx
        self.query_one("#b-rollback", Button).disabled = not self.in_tx
        # Commit / Rollback only appear while they can do something
        self.query_one("#b-commit", Button).display = self.in_tx
        self.query_one("#b-rollback", Button).display = self.in_tx

    @on(Button.Pressed, "#b-auto")
    def action_toggle_autocommit(self) -> None:
        if self.run_conn_id is not None:
            self.notify("Wait for the query to finish", severity="warning")
            return
        want = not self.autocommit
        if want and self.in_tx:
            self.notify("Turning auto-commit on also COMMITs the open transaction", severity="warning")
        self.tx_worker("autocommit_on" if want else "autocommit_off")

    @on(Button.Pressed, "#b-commit")
    def action_commit(self) -> None:
        self.tx_worker("commit")

    @on(Button.Pressed, "#b-rollback")
    def action_rollback(self) -> None:
        self.tx_worker("rollback")

    @work(thread=True, exclusive=True, group="tx")
    def tx_worker(self, what: str, then=None) -> None:
        msgs: list[Text] = []
        try:
            c = self.session_conn(msgs)
            if what == "commit":
                c.commit()
                note = Text("✓ COMMIT — the transaction's changes are saved.", style=f"bold {design.GREEN}")
            elif what == "rollback":
                c.rollback()
                note = Text("↶ ROLLBACK — the transaction's changes were undone.", style=f"bold {design.ORANGE}")
            elif what == "autocommit_on":
                c.autocommit(True)
                note = Text("☑ SET autocommit = 1 — every statement is saved at once.", style=design.GREEN)
            else:
                c.autocommit(False)
                note = Text("☐ SET autocommit = 0 — changes now wait for ✓ Commit.", style=design.YELLOW)
            self.autocommit = bool(c.get_autocommit())
            self.in_tx = bool(c.server_status & 1)
        except Exception as e:
            note = Text(f"✗ {what}: {err_text(e)}", style="bold red")

        def show() -> None:
            for m in msgs + [note]:
                self.out.write(m)
            self.out.scroll_end(animate=False)
            self.query_one("#results", TabbedContent).active = "out-tab"
            self.update_tx()
            if then:
                then()
        self.call_from_thread(show)

    async def show_results(self, msgs, sets, what: str, took: float, errors: int, new_db) -> None:
        self.query_one("#b-stop", Button).disabled = True
        self.query_one("#b-stop", Button).display = False
        log = self.out
        log.clear()
        log.write(Text(f"▶ Ran {what} on {self.db or '(no database)'} · {dbx.ACTIVE['name']}", style="bold yellow"))
        for m in msgs:
            log.write(m)
        summary = f"\n{'✗' if errors else '✓'} Done in {took:.2f}s" + (f" · {errors} error(s)" if errors else "")
        log.write(Text(summary, style="bold red" if errors else "bold green"))
        log.scroll_home(animate=False)
        res = self.query_one("#results", TabbedContent)
        for pane in list(res.query(ResultPane)):
            await res.remove_pane(pane.id)
        for i, (stmt, headers, rows, total, ms, edit, why, stats) in enumerate(sets[:20], 1):
            await res.add_pane(ResultPane(i, stmt, headers, rows, total, ms, edit, why, stats))
        res.active = "result-1" if sets and not errors else "out-tab"
        self.set_status(
            Text(f"{'✗' if errors else '✓'} {took:.2f}s · {len(sets)} result(s)" + (f" · {errors} error(s)" if errors else ""),
                 style="red" if errors else "green"))
        if self.db and engines.is_mysql(dbx.ACTIVE):
            try:
                if self.db.lower() not in (d.lower() for d in dbx.databases()):
                    self.notify(f"The database '{self.db}' no longer exists (dropped somewhere else), so none is "
                                f"selected now. Pick one with ⌥D.", severity="warning", timeout=10)
                    self.db, self.sess_db = "", None
                    self.db_changed = True
            except Exception:
                pass
        if new_db or getattr(self, "db_changed", False):
            self.db_changed = False
            self.update_bars()
        self.update_tx()
        self.refresh_db_tree()

    def insert_into_editor(self, sql: str) -> None:
        if not self.current:
            self.notify("Open or create a file first (⌥N), then try again", severity="warning")
            return
        work = self.query_one("#work", TabbedContent)
        work.active = "editor-tab"
        ed = self.editor
        ed.move_cursor(ed.document.end)
        ed.insert(("" if ed.text.endswith("\n") or not ed.text else "\n") + sql + "\n")
        ed.focus()

    def action_format_sql(self) -> None:
        if not self.current or self.editor.disabled:
            return
        ed = self.editor
        if ed.selected_text.strip():
            a, b = sorted([ed.selection.start, ed.selection.end])
            ed.replace(et.format_sql(ed.selected_text).rstrip("\n"), a, b)
        else:
            new = et.format_sql(ed.text)
            ed.replace(new, (0, 0), ed.document.end)
        self.update_bars()

    def action_explain(self, analyze: bool = False, stmt: str | None = None) -> None:
        if not self.need_mysql("Visual Explain"):
            return
        if stmt is None:
            if not self.current:
                return
            sel = self.editor.selected_text.strip()
            stmt = sel.rstrip(";") if sel else et.statement_at(self.editor.text, self.cursor_offset())
        if not stmt or not et.EXPLAINABLE.match(et.strip_leading_comments(stmt)):
            self.notify("Put the cursor in a SELECT / UPDATE / DELETE / INSERT statement to explain it",
                        severity="warning")
            return
        self.explain_worker(stmt, analyze)

    @work(thread=True, exclusive=True, group="explain")
    def explain_worker(self, stmt: str, analyze: bool) -> None:
        try:
            with dbx.conn(self.db or None) as c, c.cursor() as cur:
                cur.execute("EXPLAIN FORMAT=TRADITIONAL " + stmt)
                headers = [d[0] for d in cur.description]
                rows = cur.fetchall()
                cur.execute("EXPLAIN FORMAT=TREE " + stmt)
                tree = cur.fetchone()[0]
                real = None
                if analyze:
                    cur.execute("EXPLAIN ANALYZE " + stmt)
                    real = cur.fetchone()[0]
                vjson = None
                try:
                    cur.execute(("EXPLAIN ANALYZE FORMAT=JSON " if analyze else "EXPLAIN FORMAT=JSON ") + stmt)
                    vjson = cur.fetchone()[0]
                except Exception:
                    pass
        except Exception as e:
            self.call_from_thread(self.notify, f"Can't explain: {err_text(e)}", severity="error", timeout=10)
            return
        self.call_from_thread(self.show_explain, stmt, headers, rows, tree, real, vjson, analyze)

    async def show_explain(self, stmt, headers, rows, tree, real, vjson=None, analyze=False) -> None:
        res = self.query_one("#results", TabbedContent)
        if res.query("#explain-pane"):
            await res.remove_pane("explain-pane")
        pane = et.ExplainPane(stmt, headers, rows, tree, real, vjson, analyze)
        await res.add_pane(pane)
        res.active = "explain-pane"
        try:   # focus inside another tab would pull that tab back to the front
            pane.query_one(VerticalScroll).focus()
        except Exception:
            pass

    def action_history(self) -> None:
        if not self.current:
            self.notify("Open or create a file first (⌥N)", severity="warning")
            return

        def done(res) -> None:
            if not res:
                return
            ed = self.editor
            if res["action"] == "insert":
                if ed.selected_text:
                    a, b = sorted([ed.selection.start, ed.selection.end])
                    ed.replace(res["sql"], a, b)
                else:
                    row, col = ed.cursor_location
                    prefix = "" if col == 0 else "\n"
                    ed.insert(prefix + res["sql"] + "\n")
                ed.focus()
            else:
                self.start_run(res["sql"], "query from history", None)
        self.push_screen(et.HistoryScreen(self.editor.selected_text), done)

    # ================= database side =================
    def set_db(self, name: str) -> None:
        self.db = name
        self.update_bars()
        self.refresh_db_tree()

    def refresh_db_tree(self) -> None:
        self.sql_schema.load(dbx, self.db)
        try:
            self.query_one("#dbtree", DbTree).rebuild(self.db)
        except Exception as e:  # never let the tree crash the app
            self.notify(err_text(e), severity="error")

    def close_pane(self, pane_id_: str) -> None:
        work = self.query_one("#work", TabbedContent)
        work.remove_pane(pane_id_)
        work.active = "editor-tab"

    async def _open_pane(self, pane) -> None:
        work = self.query_one("#work", TabbedContent)
        if not work.query(f"#{pane.id}"):
            await work.add_pane(pane)
        work.active = pane.id

    def open_table(self, database: str, table: str) -> None:
        pid = pane_id("t", database, table)
        work = self.query_one("#work", TabbedContent)
        if work.query(f"#{pid}"):
            work.active = pid
            work.query_one(f"#{pid}", TablePane).load()
        else:
            self.run_worker(self._open_pane(TablePane(database, table)))

    @on(Tree.NodeSelected, "#dbtree")
    def db_node(self, event: Tree.NodeSelected) -> None:
        self.post_db_node(event.node.data)

    @on(DbTree.Menu)
    def db_menu(self, event) -> None:
        import dbmenu
        if event.data[0] == "gtable":
            self.generic_table_menu(event.data[1], event.data[2])
            return
        if not engines.is_mysql(dbx.ACTIVE):
            self.need_mysql("That menu")
            return
        dbmenu.open_menu(self, event.data)

    def generic_table_menu(self, schema: str, table: str) -> None:
        eng = engines.engine(dbx.ACTIVE)
        full = engines.qualified(eng, schema, table)
        cols = []
        try:
            with engines.open_conn(dbx.ACTIVE, dbx.password(), self.db or None) as c:
                cols = [col for col, _, _ in engines.catalog(c).get(schema, {}).get(table, {}).get("columns", [])]
        except Exception:
            pass
        qc = [engines.quote(eng, x) for x in cols] or ["*"]
        items = [("rows", "▦ Select rows (first 1000)"), ("count", "# Count rows"),
                 ("select", "✎ SELECT with every column → editor"),
                 ("insert", "✎ INSERT template → editor"), ("name", "⧉ Copy the table name")]

        def picked(k) -> None:
            if k == "rows":
                self.start_run(engines.select_rows(eng, schema, table), f"{table} rows", None)
            elif k == "count":
                self.start_run(f"SELECT COUNT(*) AS rows_in_{table} FROM {full};", f"count {table}", None)
            elif k == "select":
                self.insert_into_editor(f"SELECT {', '.join(qc)}\nFROM {full};")
            elif k == "insert":
                self.insert_into_editor(f"INSERT INTO {full} ({', '.join(qc)})\nVALUES ("
                                        + ", ".join(f"<{x}>" for x in cols) + ");")
            elif k == "name":
                from results import copy_text
                copy_text(self, full)
                self.notify(f"Copied {full}")
        self.push_screen(et.PickScreen(f"{engines.label(dbx.ACTIVE)} table {table}", items), picked)

    def post_db_node(self, data) -> None:
        if not data:
            return
        kind, *rest = data
        if kind == "gtable":                       # other engines: open the table's rows
            eng = engines.engine(dbx.ACTIVE)
            self.query_one("#work", TabbedContent).active = "editor-tab"
            self.start_run(engines.select_rows(eng, rest[0], rest[1]), f"{rest[1]} rows", None)
            return
        if kind == "gcol":
            return
        if kind == "db_menu":
            import dbmenu
            dbmenu.open_menu(self, ("db", rest[0]))
            return
        if kind == "tools":
            self.tools_menu()
            return
        if not engines.is_mysql(dbx.ACTIVE) and kind not in (
                "db", "refresh", "connections", "window", "scripting", "plugins", "models", "migrate", "search"):
            self.need_mysql("That tool")
            return
        if kind == "db":
            if rest[0] != self.db:
                self.db = rest[0]
                self.update_bars()
                self.call_after_refresh(self.refresh_db_tree)
        elif kind in ("table", "col"):
            self.open_table(rest[0], rest[1])
        elif kind == "new_table":
            self.new_table(rest[0])
        elif kind == "er":
            self.run_worker(self._open_pane(ERPane(rest[0])))
        elif kind == "import":
            self.import_csv(rest[0])
        elif kind == "logs":
            from serverlogs import LogsPane
            work = self.query_one("#work", TabbedContent)
            if work.query("#logs-pane"):
                work.active = "logs-pane"
            else:
                self.run_worker(self._open_pane(LogsPane()))
        elif kind in ("backup", "restore", "backups"):
            from backup import BackupPane
            self.run_worker(self._open_pane(BackupPane(rest[0] if rest else None,
                                                       "import" if kind == "restore" else "export")))
        elif kind == "drop_db":
            self.drop_database(rest[0])
        elif kind == "new_db":
            self.new_database()
        elif kind == "object":
            self.run_worker(self._open_pane(ObjectPane(rest[0], rest[1], rest[2])))
        elif kind == "new_object":
            self.run_worker(self._open_pane(ObjectPane(rest[0], rest[1], None)))
        elif kind in ("dashboard", "reports", "variables", "compare"):
            import compare
            import perf
            pane = {"dashboard": perf.DashboardPane, "reports": perf.ReportsPane,
                    "variables": perf.VariablesPane, "compare": compare.ComparePane}[kind]()
            work = self.query_one("#work", TabbedContent)
            if work.query(f"#{pane.id}"):
                work.active = pane.id
            else:
                self.run_worker(self._open_pane(pane))
        elif kind == "scripting":
            import scripting
            scripting.open_scripting(self)
        elif kind == "plugins":
            import scripting
            scripting.open_plugins_menu(self)
        elif kind == "window":
            import windows
            windows.pick_and_open(self)
        elif kind == "models":
            import model
            model.start_menu(self)
        elif kind == "reverse":
            import model
            model.reverse(self, rest[0])
        elif kind == "migrate":
            from migrate import MigrateScreen

            def migrated(target):
                if target:
                    self.set_db(target)
            self.push_screen(MigrateScreen(), migrated)
        elif kind == "connections":
            self.action_connections()
        elif kind == "server":
            self.run_worker(self._open_pane(ServerPane()))
        elif kind == "refresh":
            self.refresh_db_tree()
        elif kind == "search":
            self.action_search_objects()

    def tools_menu(self) -> None:
        """Everything that used to be listed at the bottom of the Database sidebar."""
        items = [("§db", "Databases"),
                 ("search", "🔍 Search objects…   F6"),
                 ("compare", "⇄ Compare databases"),
                 ("migrate", "⇪ Migrate from SQLite, CSV, PostgreSQL, SQL Server…"),
                 ("backups", "⤓ Backup & restore"),
                 ("models", "📐 Models (design offline)…"),
                 ("§server", "Server"),
                 ("server", "⚙ Server status & users"),
                 ("logs", "📜 Server logs"),
                 ("dashboard", "📈 Performance dashboard"),
                 ("reports", "📊 Performance reports"),
                 ("variables", "🎛 Server variables"),
                 ("§conn", "Connections"),
                 ("connections", "🔌 Connections…   ⌥K"),
                 ("window", "🪟 Open a connection in a new window…"),
                 ("§more", "More"),
                 ("scripting", "🐍 Scripting shell"),
                 ("plugins", "🧩 Plugins…"),
                 ("refresh", "↻ Refresh the sidebar")]
        self.push_screen(et.PickScreen("🧰 Tools", items), lambda k: k and self.post_db_node((k,)))

    def table_refs(self, database: str) -> list[str]:
        out = []
        for t, ty in dbx.tables(database):
            if ty == "BASE TABLE":
                out += [f"{t}.{k}" for k in dbx.primary_key(database, t)]
        return out

    def new_table(self, database: str) -> None:
        def done(res):
            if not res:
                return
            name, sql = res
            try:
                dbx.execute(sql, db=database)
            except Exception as e:
                self.notify(f"{err_text(e)}", severity="error", timeout=10)
                return
            self.notify(f"Table {name} created")
            self.refresh_db_tree()
            self.open_table(database, name)
        self.push_screen(NewTableScreen(database, self.table_refs(database)), done)

    def new_database(self) -> None:
        def done(res):
            name = (res or {}).get("n", "").strip()
            if not name:
                return
            try:
                dbx.execute(f"CREATE DATABASE {dbx.q(name)}")
            except Exception as e:
                self.notify(err_text(e), severity="error")
                return
            self.notify(f"Database {name} created")
            self.set_db(name)
        self.push_screen(FormScreen("New database", [("n", "Name", "e.g. school", "")], button="Create"), done)

    def drop_database(self, database: str) -> None:
        def done(yes):
            if not yes:
                return
            try:
                dbx.execute(f"DROP DATABASE {dbx.q(database)}")
            except Exception as e:
                self.notify(err_text(e), severity="error")
                return
            self.notify(f"Database {database} deleted")
            work = self.query_one("#work", TabbedContent)
            for pane in list(work.query(TablePane)) + list(work.query(ERPane)):
                if pane.database == database:
                    work.remove_pane(pane.id)
            work.active = "editor-tab"
            if self.db == database:
                rest = dbx.databases()
                self.db = rest[0] if rest else "practice"
                self.update_bars()
            self.refresh_db_tree()
        self.push_screen(ConfirmScreen(
            f"Delete database {database}?",
            f"DROP DATABASE `{database}`;\n\nEvery table and row in it is gone for good. Make a backup first if unsure.",
            "Delete database", danger=True, type_to_confirm=database), done)

    # ----- CSV / backup -----
    def export_table_csv(self, database: str, table: str) -> None:
        def save(path: str) -> None:
            if not path.lower().endswith(".csv"):
                path += ".csv"
            try:
                with dbx.conn(database) as c, c.cursor() as cur, open(path, "w", newline="") as f:
                    cur.execute(f"SELECT * FROM {dbx.q(table)}")
                    w = csv.writer(f)
                    w.writerow([d[0] for d in cur.description])
                    n = 0
                    for row in cur:
                        w.writerow(["" if v is None else v for v in row])
                        n += 1
            except Exception as e:
                self.notify(err_text(e), severity="error")
                return
            self.notify(f"Exported {n} rows to {short(Path(path))}")
        self.finder("save", save, "Export table as CSV", f"{table}.csv")

    def import_csv(self, database: str, into: str | None = None) -> None:
        names = [t for t, ty in dbx.tables(database) if ty == "BASE TABLE"]

        def done(opts):
            if opts:
                self.do_import(database, opts)
        self.push_screen(ImportScreen(database, names, into), done)

    def do_import(self, database: str, o: dict) -> None:
        try:
            with open(o["path"], encoding="utf-8-sig", newline="") as f:
                sample = f.read(4096)
                f.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                except csv.Error:
                    dialect = csv.excel
                rows = list(csv.reader(f, dialect))
        except OSError as e:
            self.notify(str(e), severity="error")
            return
        rows = [r for r in rows if any(c.strip() for c in r)]
        if not rows:
            self.notify("The CSV file is empty", severity="warning")
            return
        width = max(len(r) for r in rows)
        if o["header"]:
            header, rows = rows[0], rows[1:]
        else:
            header = [f"col{i + 1}" for i in range(width)]
        header = (header + [f"col{i + 1}" for i in range(len(header), width)])[:width]
        rows = [(r + [""] * width)[:width] for r in rows]
        names, seen = [], set()
        for h in header:
            n = dbx.safe_name(h)
            while n in seen:
                n += "_2"
            seen.add(n)
            names.append(n)
        try:
            if o["target"] == "__new__":
                table = o["name"]
                cols = []
                if o["add_id"] and "id" not in names:
                    cols.append(dict(name="id", type="INT", pk=True, ai=True, nn=True))
                for i, n in enumerate(names):
                    cols.append(dict(name=n, type=dbx.infer_type([r[i] for r in rows[:2000]]),
                                     pk=(n == "id" and o["add_id"])))
                dbx.execute(dbx.create_table_sql(table, cols), db=database)
                target_cols = names
            else:
                table = o["target"]
                tcols = [c["name"] for c in dbx.columns(database, table)]
                if o["header"] and all(n in tcols for n in names):
                    target_cols = names
                else:
                    free = [c["name"] for c in dbx.columns(database, table) if "auto_increment" not in c["extra"]]
                    target_cols = free[:width]
                    rows = [r[:len(target_cols)] for r in rows]
            sql = (f"INSERT INTO {dbx.q(table)} ({', '.join(dbx.q(c) for c in target_cols)}) "
                   f"VALUES ({', '.join(['%s'] * len(target_cols))})")
            vals = [[None if v == "" else v for v in r] for r in rows]
            with dbx.conn(database) as c, c.cursor() as cur:
                for i in range(0, len(vals), 500):
                    cur.executemany(sql, vals[i:i + 500])
        except Exception as e:
            self.notify(f"Import stopped: {err_text(e)}", severity="error", timeout=12)
            self.refresh_db_tree()
            return
        self.notify(f"Imported {len(vals)} rows into {table}")
        self.refresh_db_tree()
        self.open_table(database, table)

    # ================= connections =================
    def action_home(self, first: bool = False) -> None:
        """Workbench-style Home: connection tiles; picking one connects."""
        from home import HomeScreen
        if isinstance(self.screen, HomeScreen):
            return

        def done(res) -> None:
            if res:
                self.switch_connection(res["profile"], res["password"])
            else:
                self.update_bars()
        auto, self.auto_connect = getattr(self, "auto_connect", None) if first else None, None
        self.push_screen(HomeScreen(dbx.ACTIVE["id"], first=first, auto_connect=auto), done)

    def on_click(self, event) -> None:
        w = getattr(event, "widget", None)
        if w is not None and w.id == "t-conn":
            self.action_home()

    def action_connections(self) -> None:
        def done(res) -> None:
            if res:
                self.switch_connection(res["profile"], res["password"])
            else:
                self.update_bars()
        self.push_screen(ConnectionsScreen(dbx.ACTIVE["id"]), done)

    def switch_connection(self, profile: dict, password: str | None) -> None:
        if self.in_tx:
            self.notify("The open transaction was rolled back (you switched connection)", severity="warning",
                        timeout=10)
        self.close_session()
        self.update_tx()
        dbx.use(profile, password if password else None)
        work = self.query_one("#work", TabbedContent)
        for pane in list(work.query(TabPane)):
            if pane.id and pane.id != "editor-tab" and pane.parent and pane.parent.parent is work:
                work.remove_pane(pane.id)
        work.active = "editor-tab"
        self.db = profile.get("schema") or ""
        ses, self.restore = getattr(self, "restore", {}) or {}, {}
        if ses.get("conn") == profile.get("id") and ses.get("db"):
            self.db = ses["db"]                      # back to the database you were in last time
        if engines.engine(profile) == "sqlite":
            self.db = Path(engines.sqlite_path(profile)).name
        if not self.db and engines.is_mysql(profile):
            try:
                mine = dbx.databases()
                if len(mine) == 1:                 # only one database of your own: use it
                    self.db = mine[0]
            except Exception:
                pass
        if self.db and engines.is_mysql(profile):
            try:
                if self.db not in dbx.databases():
                    self.notify(f"The default database '{self.db}' of {profile['name']} no longer exists, so none "
                                f"is selected. Pick one with ⌥D (or fix the profile in ⌥K Connections).",
                                severity="warning", timeout=12)
                    self.db = ""
            except Exception:
                pass
        self.update_bars()
        self.refresh_db_tree()
        if not engines.is_mysql(profile):
            ok, msg = engines.test(profile, password)
            lines = msg.splitlines()
            self.notify(f"Connected to {profile['name']}: {lines[1] if ok and len(lines) > 1 else msg}",
                        severity="information" if ok else "error", timeout=8 if ok else 12)
            return
        try:
            ver = dbx.query("SELECT VERSION(), CURRENT_USER()")[1][0]
            self.notify(f"Connected to {profile['name']}: MySQL {ver[0]} as {ver[1]}")
        except Exception as e:
            self.notify(f"{profile['name']}: {err_text(e)}", severity="error", timeout=12)

    def action_quit_app(self) -> None:
        if self.in_tx:
            from editor_tools import PickScreen

            def picked(what) -> None:
                if what in ("commit", "rollback"):
                    self.tx_worker(what, then=self._really_quit)
                elif what == "quit":
                    self._really_quit()
            self.push_screen(PickScreen("A transaction is open — your changes are not saved yet. Quit how?",
                                        [("commit", "✓ Commit the changes, then quit"),
                                         ("rollback", "↶ Roll back (undo) the changes, then quit"),
                                         ("cancel", "← Don't quit")]), picked)
            return
        self._really_quit()

    def _really_quit(self) -> None:
        self.term_cursor(False)
        try:
            self._driver.write("\x1b[0 q")   # give the terminal its normal cursor shape back
        except Exception:
            pass
        self.save_current()
        self.save_session()
        self.close_session()
        cx.close_tunnels()
        self.exit()


def start_watchdog(app: "SqlPractice") -> None:
    """Quit when the terminal goes away (window closed, parent shell gone).

    Without this, an app whose terminal disappeared could keep running forever
    with no window, using a full CPU core. Runs in its own thread so it still
    works even if the app's event loop is stuck."""
    import threading

    parent = os.getppid()

    def lost_terminal() -> bool:
        if os.getppid() != parent:          # the shell that started us is gone
            return True
        try:
            return not os.isatty(sys.__stdout__.fileno()) or not os.ttyname(sys.__stdout__.fileno())
        except (OSError, ValueError):
            return True

    def watch() -> None:
        while True:
            time.sleep(2)
            if not lost_terminal():
                continue
            try:                             # polite exit: save the open file first
                app.call_from_thread(app.action_quit_app)
            except Exception:
                pass
            time.sleep(3)
            try:
                app.save_current()
            except Exception:
                pass
            cx.close_tunnels()
            os._exit(0)                      # still here: force it

    threading.Thread(target=watch, name="terminal-watchdog", daemon=True).start()

    import signal

    def hung_up(signum, frame) -> None:   # terminal closed / killed: save, then go
        try:
            app.save_current()
        except Exception:
            pass
        cx.close_tunnels()
        os._exit(0)

    signal.signal(signal.SIGHUP, hung_up)
    signal.signal(signal.SIGTERM, hung_up)


def main(argv: list[str]) -> None:
    data = cx.load()
    none_saved = not data["profiles"]
    profile = (cx.find(data, data["default"]) or data["profiles"][0]) if data["profiles"] else cx.default_profile()
    dbx.use(profile)
    root, db, start = HOME_SQL, profile.get("schema") or "", None
    auto = None
    if "--connect" in argv:          # opened as a new window: sql --connect <id> [folder]
        i = argv.index("--connect")
        auto = argv[i + 1] if i + 1 < len(argv) else None
        argv = argv[:i] + argv[i + 2:]
    for a in argv:
        p = Path(a).expanduser()
        if p.is_dir():
            root = p.resolve()
        elif p.is_file() or a.lower().endswith(".sql"):
            start = p.resolve()
            root = start.parent
        else:
            db = a
    root.mkdir(parents=True, exist_ok=True)
    app = SqlPractice(root, db, start, show_home=not argv or bool(auto) or none_saved)
    app.auto_connect = auto
    start_watchdog(app)
    try:
        app.run()
    finally:
        cx.close_tunnels()
        try:   # the app switched the cursor to a blinking line; give the shell its usual cursor back
            sys.stdout.write("\x1b[0 q\x1b[?25h\x1b]22;default\x1b\\")
            sys.stdout.flush()
        except Exception:
            pass


if __name__ == "__main__":
    main(sys.argv[1:])
