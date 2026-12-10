"""⏱ Timeline: every run of the same statement side by side — time, rows returned, rows examined.

Run a query, add an index, run it again: the timeline shows the before/after at a glance."""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, DataTable, Static, TabPane

import db
import design
import editor_tools as et

BAR = 12


def key(sql: str) -> str:
    return " ".join(et.strip_leading_comments(sql).rstrip("; \n").split()).lower()


def groups(conn: str, only_repeated: bool = False) -> list[dict]:
    """Statements of this connection, newest first, each with its runs (oldest first)."""
    by: dict[str, dict] = {}
    for h in et.load_history():
        if h.get("conn") != conn or not h.get("sql"):
            continue
        k = key(h["sql"])
        g = by.setdefault(k, {"sql": h["sql"], "db": h.get("db") or "", "runs": []})
        g["runs"].append(h)
        g["last"] = h.get("t", "")
    out = [g for g in by.values() if not only_repeated or len(g["runs"]) > 1]
    return sorted(out, key=lambda g: g["last"], reverse=True)


def _num(v) -> str:
    if v is None:
        return "–"
    return f"{v:,}" if isinstance(v, int) else str(v)


def detail(g: dict) -> Text:
    runs = g["runs"][-25:]
    ok = [r for r in runs if r.get("ok")]
    t = Text()
    t.append(et.first_line(g["sql"], 200) + "\n", style=f"bold {design.BLUE}")
    t.append(f"database {g['db'] or '–'} · {len(g['runs'])} run(s)\n\n", style=design.MUTED)
    if not ok:
        t.append("No successful run yet.", style=design.CORAL)
        return t
    top = max(r.get("ms", 0) or 0 for r in ok) or 1
    first = ok[0]
    t.append(f"{'time':<6}{'took':>10} {'rows':>7} {'examined':>8}\n", style=f"bold {design.MUTED}")
    for r in runs:
        when = r.get("t", "")[5:16]
        if not r.get("ok"):
            t.append(f"{when[6:]:<6}{'error':>10}\n", style=design.RED)
            continue
        ms = r.get("ms", 0) or 0
        colour = design.GREEN if ms <= (first.get("ms") or 0) * 0.8 else \
            design.CORAL if ms >= (first.get("ms") or 0) * 1.25 and ms > 1 else design.TEXT
        t.append(f"{when[6:]:<6}{ms:>8.1f}ms {_num(r.get('rows')):>7} {_num(r.get('examined')):>8}  ")
        n = max(1, round(BAR * ms / top))
        t.append("█" * n + "\n", style=colour)
    last = ok[-1]
    if len(ok) > 1:
        a, b = first.get("ms") or 0, last.get("ms") or 0
        t.append("\n")
        if a and b:
            ratio = a / b if b else 0
            if b < a * 0.8:
                t.append(f"▼ {ratio:.1f}× faster than the first run", style=f"bold {design.GREEN}")
            elif b > a * 1.25:
                t.append(f"▲ {b / a:.1f}× slower than the first run", style=f"bold {design.CORAL}")
            else:
                t.append("≈ about the same speed as the first run", style=design.MUTED)
        ea, eb = first.get("examined"), last.get("examined")
        if isinstance(ea, int) and isinstance(eb, int) and ea != eb:
            t.append(f"\nRows examined: {ea:,} → {eb:,}" +
                     ("  (an index is doing its job)" if eb < ea else ""), style=design.TEAL)
    t.append("\n\nTip: times under a few ms jump around a lot — 'rows examined' is the steadier sign of an "
             "index working.", style=design.MUTED)
    return t


class TimelinePane(TabPane):
    def __init__(self) -> None:
        super().__init__("⏱ Timeline", id="timeline-pane")
        self.only_repeated = True
        self.items: list[dict] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog-like"):
            with Horizontal(classes="toolbar", id="tl-bar"):
                yield Static(Text("Every run of the same statement, side by side", style="bold"), id="tl-title")
                yield Button("Show all statements", id="tl-all", compact=True)
                yield Button("↻ Refresh", id="tl-refresh", compact=True)
            with Horizontal(id="tl-main"):
                yield DataTable(id="tl-grid", zebra_stripes=True, cursor_type="row")
                with VerticalScroll(id="tl-detail"):
                    yield Static(id="tl-text")

    def on_mount(self) -> None:
        g = self.query_one("#tl-grid", DataTable)
        g.add_columns("runs", "last", "first → last", "statement")
        self.load()

    def load(self) -> None:
        self.items = groups(db.ACTIVE.get("name", ""), self.only_repeated)
        g = self.query_one("#tl-grid", DataTable)
        g.clear()
        for i, it in enumerate(self.items[:300]):
            ok = [r for r in it["runs"] if r.get("ok")]
            trend = ""
            if len(ok) > 1:
                trend = f"{ok[0].get('ms', 0):.1f} → {ok[-1].get('ms', 0):.1f} ms"
            elif ok:
                trend = f"{ok[0].get('ms', 0):.1f} ms"
            g.add_row(str(len(it["runs"])), it["last"][5:16], trend, et.first_line(it["sql"], 70), key=str(i))
        self.query_one("#tl-all", Button).label = "Show all statements" if self.only_repeated else \
            "Only repeated ones"
        if self.items:
            self.query_one("#tl-text", Static).update(detail(self.items[0]))
        else:
            self.query_one("#tl-text", Static).update(Text(
                "Nothing yet. Run the same query twice (for example before and after adding an index) and it "
                "shows up here." if self.only_repeated else "No queries run on this connection yet.",
                style=design.MUTED))

    @on(DataTable.RowHighlighted, "#tl-grid")
    def picked(self, event: DataTable.RowHighlighted) -> None:
        try:
            it = self.items[int(event.row_key.value)]
        except (TypeError, ValueError, IndexError):
            return
        self.query_one("#tl-text", Static).update(detail(it))

    @on(Button.Pressed, "#tl-all")
    def toggle(self) -> None:
        self.only_repeated = not self.only_repeated
        self.load()

    @on(Button.Pressed, "#tl-refresh")
    def refresh_now(self) -> None:
        self.load()
