"""Query results: grid / form / statistics views, cell menu, value viewer (text, JSON,
spatial, binary), export to CSV / TSV / JSON / XML / HTML / Markdown, and the
plain-text tables used by "Run (results as text)" — like MySQL Workbench's result panel."""

from __future__ import annotations

import csv
import datetime
import decimal
import html
import io
import json
import re
import struct
from pathlib import Path

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.coordinate import Coordinate
from textual.screen import ModalScreen
from textual.widgets import Button, ContentSwitcher, DataTable, Static, TabPane, TextArea

import design
from editor_tools import cell, first_line


# =====================================================================
#  plain text (Run → results as text) and statistics
# =====================================================================

def plain(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, (bytes, bytearray)):
        g = geometry_wkt(v)
        if g:
            return g
        try:
            return v.decode()
        except UnicodeDecodeError:
            return "0x" + v.hex().upper()
    return str(v)


def text_table(headers: list[str], rows, total: int) -> list[Text]:
    """A table drawn like the mysql command line client does."""
    data = [[plain(v).replace("\n", "\\n") for v in r] for r in rows]
    w = [len(h) for h in headers]
    for r in data:
        for i, v in enumerate(r):
            w[i] = min(max(w[i], len(v)), 60)
    sep = "+" + "+".join("-" * (x + 2) for x in w) + "+"
    out = [Text(sep, style=design.MUTED)]
    out.append(Text("| " + " | ".join(h.ljust(x)[:x] for h, x in zip(headers, w)) + " |", style=f"bold {design.BLUE}"))
    out.append(Text(sep, style=design.MUTED))
    for r, raw in zip(data, rows):
        t = Text("| ", style=design.MUTED)
        for i, (v, x) in enumerate(zip(r, w)):
            v = v if len(v) <= x else v[:x - 1] + "…"
            num = isinstance(raw[i], (int, float, decimal.Decimal)) and not isinstance(raw[i], bool)
            t.append(v.rjust(x) if num else v.ljust(x), style="dim italic" if raw[i] is None else "")
            t.append(" | " if i < len(r) - 1 else " |", style=design.MUTED)
        out.append(t)
    out.append(Text(sep, style=design.MUTED))
    more = f" (showing {len(rows)})" if total > len(rows) else ""
    for t in out:                 # a table line never wraps: it scrolls sideways instead
        t.no_wrap, t.overflow = True, "ignore"
    out.append(Text(f"{total} row{'s' if total != 1 else ''} in set{more}", style=design.GREEN))
    return out


def _ms(ps) -> str:
    v = (ps or 0) / 1e9
    return f"{v:.2f} ms" if v < 1000 else f"{v / 1000:.2f} s"


def stats_line(s: dict) -> Text:
    """One compact line under each statement in the Output."""
    t = Text("  ↳ ", style=design.MUTED)
    t.append(_ms(s["timer_ps"]), style=design.MUTED)
    t.append(f" · examined {s['rows_examined']} row(s)", style=design.MUTED)
    if s["rows_sent"]:
        t.append(f" · sent {s['rows_sent']}", style=design.MUTED)
    if s["full_scan"] or s["no_index_used"]:
        t.append(" · full table scan ⚠", style=design.YELLOW)
    if s["full_join"]:
        t.append(" · join without index ⚠", style=design.RED)
    if s["sort_rows"]:
        t.append(f" · sorted {s['sort_rows']}", style=design.MUTED)
    if s["tmp_disk_tables"]:
        t.append(f" · {s['tmp_disk_tables']} temp table(s) on disk ⚠", style=design.RED)
    elif s["tmp_tables"]:
        t.append(f" · {s['tmp_tables']} temp table(s)", style=design.MUTED)
    return t


def stats_view(s: dict | None) -> Text:
    """The 📊 Stats view of a result: Workbench's "Query Stats"."""
    if not s:
        return Text("No statistics: performance_schema didn't record this statement.", style="dim")
    t = Text()

    def head(x):
        t.append(f"\n{x}\n", style=f"bold {design.BLUE}")

    def row(label, value, note="", bad=False):
        t.append(f"  {label:<34}", style=design.TEXT)
        t.append(f"{value}", style=f"bold {design.RED if bad else design.TEXT}")
        if note:
            t.append(f"   {note}", style=design.RED if bad else design.MUTED)
        t.append("\n")
    head("⏱  Timing")
    row("Execution time (server)", _ms(s["timer_ps"]), "time MySQL spent running it")
    row("Waiting for table locks", _ms(s["lock_ps"]), "high = another session held a lock")
    if s.get("memory"):
        row("Most memory used", f"{s['memory'] / 1024:.1f} KB")
    head("📄 Rows")
    row("Rows sent to you", s["rows_sent"])
    ratio = (s["rows_examined"] / s["rows_sent"]) if s["rows_sent"] else 0
    row("Rows MySQL had to read", s["rows_examined"],
        f"read {ratio:.0f}× more than it returned — an index could help" if ratio > 10 and s["rows_examined"] > 100
        else "", bad=ratio > 10 and s["rows_examined"] > 100)
    row("Rows changed (affected)", s["rows_affected"])
    head("🔎 Indexes and joins")
    row("Full table scans", s["full_scan"], "read every row of a table" if s["full_scan"] else "",
        bad=bool(s["full_scan"]))
    row("Joins without an index", s["full_join"], "slowest kind of join — index the join column"
        if s["full_join"] else "", bad=bool(s["full_join"]))
    row("Range reads (index range)", s["range_select"], "good: used part of an index" if s["range_select"] else "")
    row("No index used", "yes" if s["no_index_used"] else "no", bad=bool(s["no_index_used"]))
    row("No good index found", "yes" if s["no_good_index_used"] else "no", bad=bool(s["no_good_index_used"]))
    head("↕  Sorting and temporary tables")
    row("Rows sorted", s["sort_rows"], "ORDER BY / GROUP BY without a usable index" if s["sort_rows"] else "")
    row("Sort merge passes", s["sort_merge_passes"], "sort didn't fit in memory" if s["sort_merge_passes"] else "",
        bad=bool(s["sort_merge_passes"]))
    row("Temporary tables (memory)", s["tmp_tables"])
    row("Temporary tables (disk)", s["tmp_disk_tables"], "slow: spilled to disk" if s["tmp_disk_tables"] else "",
        bad=bool(s["tmp_disk_tables"]))
    head("💡 In plain words")
    tips = []
    if s["full_scan"] and s["rows_examined"] > 1000:
        tips.append("MySQL read the whole table. Add an index on the column in your WHERE/JOIN (⌥E Explain shows which).")
    elif s["full_scan"]:
        tips.append("A full scan of a small table is fine — indexes matter once tables get big.")
    if s["full_join"]:
        tips.append("A JOIN had no index to use, so MySQL compared every row with every row.")
    if s["tmp_disk_tables"]:
        tips.append("GROUP BY / DISTINCT / ORDER BY built a temporary table on disk. Fewer/smaller columns help.")
    if s["sort_rows"] and not s["full_scan"]:
        tips.append("Rows were sorted after reading; an index in ORDER BY order avoids the sort.")
    if not tips:
        tips.append("Nothing to worry about: MySQL found the rows efficiently.")
    for x in tips:
        t.append(f"  • {x}\n", style=design.TEXT)
    t.append("\nMeasured by MySQL (performance_schema.events_statements_history).", style="dim")
    return t


# =====================================================================
#  spatial values (MySQL stores SRID + WKB)
# =====================================================================

_GEOM = {1: "POINT", 2: "LINESTRING", 3: "POLYGON", 4: "MULTIPOINT", 5: "MULTILINESTRING",
         6: "MULTIPOLYGON", 7: "GEOMETRYCOLLECTION"}


def _wkb(b: bytes, i: int):
    order = "<" if b[i] == 1 else ">"
    kind = struct.unpack_from(order + "I", b, i + 1)[0]
    i += 5

    def pt(i):
        x, y = struct.unpack_from(order + "dd", b, i)
        return (x, y), i + 16

    def n(i):
        return struct.unpack_from(order + "I", b, i)[0], i + 4
    if kind == 1:
        p, i = pt(i)
        return ("POINT", p), i
    if kind == 2:
        k, i = n(i)
        pts = []
        for _ in range(k):
            p, i = pt(i)
            pts.append(p)
        return ("LINESTRING", pts), i
    if kind == 3:
        k, i = n(i)
        rings = []
        for _ in range(k):
            m, i = n(i)
            ring = []
            for _ in range(m):
                p, i = pt(i)
                ring.append(p)
            rings.append(ring)
        return ("POLYGON", rings), i
    if kind in (4, 5, 6, 7):
        k, i = n(i)
        parts = []
        for _ in range(k):
            g, i = _wkb(b, i)
            parts.append(g)
        return (_GEOM[kind], parts), i
    raise ValueError(kind)


def geometry(v) -> tuple[int, tuple] | None:
    """(srid, parsed) if v looks like a MySQL geometry value."""
    if not isinstance(v, (bytes, bytearray)) or len(v) < 25 or v[4] not in (0, 1):
        return None
    try:
        kind = struct.unpack_from("<I" if v[4] == 1 else ">I", v, 5)[0]
        if kind not in _GEOM:
            return None
        g, end = _wkb(bytes(v), 4)
        if end != len(v):
            return None
        return struct.unpack_from("<I", v, 0)[0], g
    except Exception:
        return None


def _wkt(g) -> str:
    kind, d = g
    f = lambda p: f"{p[0]:g} {p[1]:g}"  # noqa: E731
    if kind == "POINT":
        return f"POINT({f(d)})"
    if kind == "LINESTRING":
        return "LINESTRING(" + ", ".join(map(f, d)) + ")"
    if kind == "POLYGON":
        return "POLYGON(" + ", ".join("(" + ", ".join(map(f, r)) + ")" for r in d) + ")"
    return f"{kind}(" + ", ".join(_wkt(x) for x in d) + ")"


def geometry_wkt(v) -> str | None:
    g = geometry(v)
    if not g:
        return None
    srid, gg = g
    return _wkt(gg) + (f"  (SRID {srid})" if srid else "")


def _points(g) -> list[tuple[float, float]]:
    kind, d = g
    if kind == "POINT":
        return [d]
    if kind == "LINESTRING":
        return list(d)
    if kind == "POLYGON":
        return [p for r in d for p in r]
    return [p for x in d for p in _points(x)]


def plot(g, w: int = 60, h: int = 20) -> Text:
    """A small character drawing of a geometry (the spatial viewer)."""
    pts = _points(g)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    sx = (w - 1) / ((x1 - x0) or 1)
    sy = (h - 1) / ((y1 - y0) or 1)
    grid = [[" "] * w for _ in range(h)]

    def put(p, ch):
        c = int(round((p[0] - x0) * sx)) if x1 > x0 else w // 2
        r = h - 1 - (int(round((p[1] - y0) * sy)) if y1 > y0 else h // 2)
        grid[r][c] = ch

    def line(a, b):
        steps = max(abs((b[0] - a[0]) * sx), abs((b[1] - a[1]) * sy), 1)
        for k in range(int(steps) + 1):
            put((a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps), "·")

    def draw(g):
        kind, d = g
        if kind == "POINT":
            put(d, "●")
        elif kind == "LINESTRING":
            for a, b in zip(d, d[1:]):
                line(a, b)
            for p in d:
                put(p, "○")
        elif kind == "POLYGON":
            for ring in d:
                for a, b in zip(ring, ring[1:]):
                    line(a, b)
                for p in ring:
                    put(p, "◆")
        else:
            for x in d:
                draw(x)
    draw(g)
    t = Text()
    t.append(f"y {y1:g}\n", style=design.MUTED)
    for r in grid:
        t.append("│", style=design.LINE)
        t.append("".join(r), style=f"bold {design.TEAL}")
        t.append("\n")
    t.append("└" + "─" * w + "\n", style=design.LINE)
    t.append(f"y {y0:g}   x {x0:g} … {x1:g}", style=design.MUTED)
    return t


MAP_COLOURS = [design.TEAL, design.ORANGE, design.LAVENDER, design.PINK, design.YELLOW, design.BLUE, design.MINT,
               design.CORAL]


def plot_many(items: list[tuple[str, tuple]], w: int = 100, h: int = 30) -> Text:
    """Workbench's Spatial View: every shape of a result drawn on one map, a colour per row."""
    pts = [p for _, g in items for p in _points(g)]
    if not pts:
        return Text("No map shapes in this result.", style=design.MUTED)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    sx = (w - 1) / ((x1 - x0) or 1)
    sy = (h - 1) / ((y1 - y0) or 1)
    grid: list[list[tuple[str, str]]] = [[(" ", "")] * w for _ in range(h)]

    def put(p, ch, st, weak=False):
        c = int(round((p[0] - x0) * sx)) if x1 > x0 else w // 2
        r = h - 1 - (int(round((p[1] - y0) * sy)) if y1 > y0 else h // 2)
        if weak and grid[r][c][0] not in (" ", "·"):
            return          # don't let a line hide another shape's corner/point
        grid[r][c] = (ch, st)

    def line(a, b, st):
        steps = max(abs((b[0] - a[0]) * sx), abs((b[1] - a[1]) * sy), 1)
        for k in range(int(steps) + 1):
            put((a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps), "·", st, weak=True)

    def draw(g, st):
        kind, d = g
        if kind == "POINT":
            put(d, "●", st)
        elif kind == "LINESTRING":
            for a, b in zip(d, d[1:]):
                line(a, b, st)
            for p in d:
                put(p, "○", st)
        elif kind == "POLYGON":
            for ring in d:
                for a, b in zip(ring, ring[1:]):
                    line(a, b, st)
                for p in ring:
                    put(p, "◆", st)
        else:
            for x in d:
                draw(x, st)

    for i, (_, g) in enumerate(items):
        draw(g, f"bold {MAP_COLOURS[i % len(MAP_COLOURS)]}")
    t = Text()
    t.append(f"y {y1:g}\n", style=design.MUTED)
    for r in grid:
        t.append("│", style=design.LINE)
        for ch, st in r:
            t.append(ch, style=st)
        t.append("\n")
    t.append("└" + "─" * w + "\n", style=design.LINE)
    t.append(f"y {y0:g}   x {x0:g} … {x1:g}\n\n", style=design.MUTED)
    for i, (label, g) in enumerate(items):
        t.append("■ ", style=MAP_COLOURS[i % len(MAP_COLOURS)])
        t.append(f"{label}  ", style=design.TEXT)
        t.append(f"{g[0].lower()}\n", style=design.MUTED)
    return t


# =====================================================================
#  value viewer / editor
# =====================================================================

def as_json(v):
    if isinstance(v, (dict, list)):
        return v
    if isinstance(v, (bytes, bytearray)):
        try:
            v = v.decode()
        except UnicodeDecodeError:
            return None
    if isinstance(v, str) and v.strip()[:1] in ("{", "["):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return None


def hexdump(b: bytes, limit: int = 4096) -> str:
    out = []
    for i in range(0, min(len(b), limit), 16):
        chunk = b[i:i + 16]
        hx = " ".join(f"{x:02X}" for x in chunk)
        tx = "".join(chr(x) if 32 <= x < 127 else "." for x in chunk)
        out.append(f"{i:08X}  {hx:<47}  {tx}")
    if len(b) > limit:
        out.append(f"… {len(b) - limit} more bytes")
    return "\n".join(out)


class ValueScreen(ModalScreen[dict | None]):
    """Workbench's "Open Value in Editor": text, JSON (formatted), spatial (drawn), binary (hex).

    Returns {"value": new} when an editable value was changed and saved, {"null": True} for NULL."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Close", priority=True)]

    def __init__(self, title: str, value, editable: bool, why: str = "") -> None:
        super().__init__()
        self.t, self.v, self.editable, self.why = title, value, editable, why
        self.js = as_json(value)
        self.geo = geometry(value)
        self.binary = isinstance(value, (bytes, bytearray)) and not self.geo and self.js is None and \
            not self._is_text(value)

    @staticmethod
    def _is_text(b) -> bool:
        try:
            b.decode()
            return True
        except UnicodeDecodeError:
            return False

    @staticmethod
    def _is_text_file(path: str) -> bool:
        return Path(path).suffix.lower() in (".txt", ".json", ".csv", ".sql", ".md", ".xml", ".html", ".log", "")

    def kind(self) -> str:
        if self.v is None:
            return "NULL"
        if self.geo:
            return "spatial"
        if self.js is not None:
            return "JSON"
        if self.binary:
            return "binary"
        return "text"

    def compose(self) -> ComposeResult:
        k = self.kind()
        size = len(self.v) if isinstance(self.v, (bytes, bytearray, str)) else len(plain(self.v))
        with Vertical(classes="dialog valview"):
            yield Static(Text.assemble((self.t, "bold"), "   ", (f"{k} · {size} {'bytes' if isinstance(self.v, (bytes, bytearray)) else 'characters'}", design.MUTED)))
            with Horizontal(classes="toolbar"):
                if self.js is not None:
                    yield Button("{ } Formatted", id="vv-pretty", compact=True)
                    yield Button("⎯ One line", id="vv-compact", compact=True)
                    yield Button("🌳 Tree", id="vv-tree", compact=True)
                if self.geo:
                    yield Button("◇ Drawing", id="vv-draw", compact=True)
                    yield Button("WKT text", id="vv-wkt", compact=True)
                if isinstance(self.v, (bytes, bytearray)):
                    yield Button("Hex", id="vv-hex", compact=True)
                yield Button("⧉ Copy", id="vv-copy", compact=True)
                yield Button("⤓ Save to file…", id="vv-save", compact=True)
                if self.editable:
                    yield Button("⤒ Load from file…", id="vv-load", compact=True)
            with ContentSwitcher(initial="vv-text", id="vv-switch"):
                yield TextArea.code_editor(self.start_text(), language="json" if self.js is not None else None,
                                           theme="vscode_dark", read_only=not self.editable or self.binary
                                           or bool(self.geo), soft_wrap=self.js is None, id="vv-text")
                with VerticalScroll(id="vv-pic"):
                    yield Static(id="vv-picture")
            yield Static(Text("Edits are kept as a pending change — press ✓ Apply in the result to save them."
                              if self.editable else "Read-only: " + (self.why or "this result can't be edited."),
                              style=design.MUTED),
                         classes="msg")
            with Horizontal(classes="buttons"):
                if self.editable:
                    yield Button("Keep change", variant="primary", id="vv-ok")
                    yield Button("Set NULL", id="vv-null", variant="warning")
                yield Button("Close", id="vv-close")

    def start_text(self) -> str:
        if self.js is not None:
            return json.dumps(self.js, indent=2, ensure_ascii=False, default=str)
        if self.geo:
            return geometry_wkt(self.v) or ""
        if self.binary:
            return hexdump(bytes(self.v))
        return plain(self.v) if self.v is not None else ""

    def on_mount(self) -> None:
        if self.geo:
            self.show_drawing()
        self.query_one("#vv-text", TextArea).focus()

    def show_pic(self, t: Text) -> None:
        self.query_one("#vv-picture", Static).update(t)
        self.query_one("#vv-switch", ContentSwitcher).current = "vv-pic"

    @on(Button.Pressed, "#vv-draw")
    def show_drawing(self) -> None:
        self.show_pic(plot(self.geo[1]))

    @on(Button.Pressed, "#vv-wkt")
    def show_wkt(self) -> None:
        self.query_one("#vv-text", TextArea).text = geometry_wkt(self.v) or ""
        self.query_one("#vv-switch", ContentSwitcher).current = "vv-text"

    @on(Button.Pressed, "#vv-hex")
    def show_hex(self) -> None:
        self.show_pic(Text(hexdump(bytes(self.v)), style=design.TEXT))

    @on(Button.Pressed, "#vv-pretty")
    def pretty(self) -> None:
        self.query_one("#vv-text", TextArea).text = json.dumps(self.current_json(), indent=2, ensure_ascii=False,
                                                              default=str)
        self.query_one("#vv-switch", ContentSwitcher).current = "vv-text"

    @on(Button.Pressed, "#vv-compact")
    def compact(self) -> None:
        self.query_one("#vv-text", TextArea).text = json.dumps(self.current_json(), ensure_ascii=False, default=str)
        self.query_one("#vv-switch", ContentSwitcher).current = "vv-text"

    def current_json(self):
        try:
            return json.loads(self.query_one("#vv-text", TextArea).text)
        except ValueError:
            return self.js

    @on(Button.Pressed, "#vv-tree")
    def tree(self) -> None:
        t = Text()

        def walk(x, name, depth):
            pad = "  " * depth
            if isinstance(x, dict):
                t.append(f"{pad}▾ {name}", style=f"bold {design.BLUE}")
                t.append(f"  {{{len(x)} keys}}\n", style=design.MUTED)
                for k, v in x.items():
                    walk(v, k, depth + 1)
            elif isinstance(x, list):
                t.append(f"{pad}▾ {name}", style=f"bold {design.LAVENDER}")
                t.append(f"  [{len(x)} items]\n", style=design.MUTED)
                for i, v in enumerate(x):
                    walk(v, f"[{i}]", depth + 1)
            else:
                t.append(f"{pad}  {name}: ", style=design.TEXT)
                style = design.MINT if isinstance(x, str) else (design.ORANGE if isinstance(x, (int, float))
                                                                 else design.PINK)
                t.append(json.dumps(x, ensure_ascii=False) + "\n", style=style)
        walk(self.current_json(), "(root)", 0)
        self.show_pic(t)

    @on(Button.Pressed, "#vv-copy")
    def copy(self) -> None:
        copy_text(self.app, self.query_one("#vv-text", TextArea).text)
        self.app.notify("Copied the value")

    @on(Button.Pressed, "#vv-save")
    def save(self) -> None:
        def go(path: str) -> None:
            if isinstance(self.v, (bytes, bytearray)) and not self.geo and self.js is None:
                Path(path).write_bytes(bytes(self.v))
            else:
                Path(path).write_text(self.query_one("#vv-text", TextArea).text)
            self.app.notify(f"Saved to {Path(path).name}")
        self.app.finder("save", go, "Save the value to a file", "value.json" if self.js is not None else "value.txt")

    @on(Button.Pressed, "#vv-load")
    def load(self) -> None:
        def go(path: str) -> None:
            data = Path(path).read_bytes()
            raw = isinstance(self.v, (bytes, bytearray)) and not self.geo and self.js is None
            try:
                text = data.decode()
            except UnicodeDecodeError:
                text = None
            if text is None or self.binary or (raw and not self._is_text_file(path)):
                # an image, PDF, … goes into the column as raw bytes (Workbench: "Load value from file")
                self.app.notify(f"Loaded {len(data)} bytes from {Path(path).name} — press ✓ Apply to save it")
                self.dismiss({"value": data})
                return
            self.query_one("#vv-text", TextArea).text = text
        self.app.finder("file", go, "Load a value from a file")

    @on(Button.Pressed, "#vv-ok")
    def ok(self) -> None:
        text = self.query_one("#vv-text", TextArea).text
        if self.js is not None:
            try:
                json.loads(text)
            except ValueError as e:
                self.app.notify(f"Not valid JSON: {e}", severity="error")
                return
        self.dismiss({"value": text})

    @on(Button.Pressed, "#vv-null")
    def to_null(self) -> None:
        self.dismiss({"null": True})

    @on(Button.Pressed, "#vv-close")
    def close(self) -> None:
        self.dismiss(None)


# =====================================================================
#  export
# =====================================================================

EXPORTS = [("csv", "CSV — comma separated (Excel, Numbers)"), ("tsv", "TSV — tab separated"),
           ("json", "JSON — a list of objects"), ("xml", "XML — like mysql --xml"),
           ("html", "HTML — a web page with a table"), ("md", "Markdown — a table for notes / README"),
           ("sql", "SQL — INSERT statements")]


def _jsonable(v):
    if isinstance(v, (datetime.date, datetime.datetime, datetime.time, datetime.timedelta)):
        return str(v)
    if isinstance(v, decimal.Decimal):
        return float(v) if v == v.to_integral_value() or abs(v) < 1e15 else str(v)
    if isinstance(v, (bytes, bytearray)):
        return plain(v)
    return v


def export_text(fmt: str, headers: list[str], rows, table: str = "result") -> str:
    if fmt in ("csv", "tsv"):
        buf = io.StringIO()
        w = csv.writer(buf, delimiter="," if fmt == "csv" else "\t", lineterminator="\n")
        w.writerow(headers)
        for r in rows:
            w.writerow(["" if v is None else plain(v) for v in r])
        return buf.getvalue()
    if fmt == "json":
        return json.dumps([{h: _jsonable(v) for h, v in zip(headers, r)} for r in rows], indent=2,
                          ensure_ascii=False, default=str) + "\n"
    if fmt == "xml":
        out = ['<?xml version="1.0"?>', f'<resultset statement="{html.escape(table)}">']
        for r in rows:
            out.append("  <row>")
            for h, v in zip(headers, r):
                if v is None:
                    out.append(f'    <field name="{html.escape(h)}" xsi:nil="true" />')
                else:
                    out.append(f'    <field name="{html.escape(h)}">{html.escape(plain(v))}</field>')
            out.append("  </row>")
        out.append("</resultset>")
        return "\n".join(out) + "\n"
    if fmt == "html":
        th = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
        body = "\n".join("<tr>" + "".join("<td class=null>NULL</td>" if v is None else f"<td>{html.escape(plain(v))}</td>"
                                          for v in r) + "</tr>" for r in rows)
        return ("<!DOCTYPE html>\n<html><head><meta charset=utf-8><title>" + html.escape(table) + "</title>"
                "<style>body{font:14px -apple-system,sans-serif;background:#F8F1E3;color:#2E2A24;padding:20px}"
                "table{border-collapse:collapse;background:#FFFBF3}th{background:#F1E6D1;color:#2F78C8;text-align:left}"
                "th,td{border:1px solid #E2D3B8;padding:4px 10px}td.null{color:#A39679;font-style:italic}</style>"
                f"</head><body><h3>{html.escape(table)}</h3><table><tr>{th}</tr>\n{body}\n</table>"
                f"<p>{len(rows)} row(s)</p></body></html>\n")
    if fmt == "md":
        esc = lambda s: s.replace("|", "\\|").replace("\n", " ")  # noqa: E731
        out = ["| " + " | ".join(map(esc, headers)) + " |", "|" + "|".join(" --- " for _ in headers) + "|"]
        out += ["| " + " | ".join("NULL" if v is None else esc(plain(v)) for v in r) + " |" for r in rows]
        return "\n".join(out) + "\n"
    if fmt == "sql":
        from pymysql.converters import escape_item
        cols = ", ".join(f"`{h}`" for h in headers)
        vals = [("(" + ", ".join(escape_item(v, "utf8mb4") for v in r) + ")") for r in rows]
        return f"INSERT INTO `{table}` ({cols}) VALUES\n" + ",\n".join(vals) + ";\n"
    raise ValueError(fmt)


def copy_text(app, text: str) -> None:
    app.copy_to_clipboard(text)
    try:
        import subprocess
        subprocess.run(["pbcopy"], input=text, text=True)
    except OSError:
        pass


# =====================================================================
#  the result pane
# =====================================================================

class RGrid(DataTable):
    """Result grid that also opens a cell menu on right-click."""

    class Menu(Message):
        def __init__(self, row: int, col: int) -> None:
            super().__init__()
            self.row, self.col = row, col

    BINDINGS = [Binding("m", "menu", "Cell menu", show=False),
                Binding("v", "viewer", "Open value", show=False)]

    async def _on_click(self, event: events.Click) -> None:
        if event.button == 3:
            meta = event.style.meta
            if "row" in meta and "column" in meta and meta["row"] >= 0 and meta["column"] >= 0:
                self.cursor_coordinate = Coordinate(meta["row"], meta["column"])
                self.post_message(self.Menu(meta["row"], meta["column"]))
            event.stop()
            return
        await super()._on_click(event)

    def action_menu(self) -> None:
        r, c = self.cursor_coordinate
        self.post_message(self.Menu(r, c))

    def action_viewer(self) -> None:
        p = next((a for a in self.ancestors if isinstance(a, ResultPane)), None)
        if p:
            p.open_value()


class ResultPane(TabPane):
    """One result set, like a Workbench result tab: Grid / Form / Stats views, editing when it comes
    from one table with its primary key, a cell menu (right-click or M) and exports."""

    def __init__(self, n: int, stmt: str, headers: list[str], rows: list[tuple], total: int, ms: float,
                 edit: dict | None = None, why: str = "", stats: dict | None = None,
                 pane_id: str | None = None, title: str | None = None) -> None:
        self.label_text = title or f"Result {n}"
        super().__init__(self.label_text, id=pane_id or f"result-{n}")
        self.n = n
        self.pinned = bool(pane_id and pane_id.startswith("pin-"))
        self.stmt, self.headers, self.rows, self.total, self.ms = stmt, headers, [list(r) for r in rows], total, ms
        self.edit, self.why, self.stats = edit, why, stats
        self.changes: dict[tuple[int, int], object] = {}
        self.deleted: set[int] = set()
        self.added: list[dict] = []
        self.form_row = 0

    def compose(self) -> ComposeResult:
        shown = len(self.rows)
        more = f" (showing first {shown})" if self.total > shown else ""
        with Horizontal(classes="toolbar rbar"):
            yield Button("▦ Grid", id="r-grid", compact=True, tooltip="All rows in a table")
            yield Button("☰ Form", id="r-form", compact=True, tooltip="One row at a time, field by field")
            yield Button("∑ Stats", id="r-stats", compact=True, tooltip="What MySQL did to get these rows")
            if self.geo_cols:
                yield Button("◍ Map", id="r-map", compact=True, tooltip="Draw every map shape of the result together")
            if self.chart_cols[1] and self.rows:
                yield Button("▮ Chart", id="r-chart", compact=True, tooltip="Bar or line chart of the number columns")
            if self.edit:
                yield Static("│", classes="vsep")
                yield Button("✎ Edit", id="r-edit", compact=True, tooltip="Edit the selected cell (or press Enter)")
                yield Button("＋ Row", id="r-add", compact=True)
                yield Button("✕ Row", id="r-del", compact=True, tooltip="Mark the selected row for deletion")
                yield Button("✓ Apply", id="r-apply", compact=True, disabled=True)
                yield Button("↺ Discard", id="r-discard", compact=True, disabled=True)
            yield Static("", classes="rspring")
            info = Static(f"{self.total} row{'s' if self.total != 1 else ''}{more} · {self.ms:.0f} ms"
                          + ("" if self.edit or self.pinned else " · read-only"), classes="pageinfo")
            info.tooltip = (None if self.edit else (self.why or "read-only") +
                            "\nRight-click a cell (or press M) for its menu; V opens a long value.")
            yield info
            if self.pinned:
                yield Button("⇄ Compare", id="r-compare", compact=True,
                             tooltip="Which rows differ between this pinned result and another result")
                yield Button("✕ Unpin", id="r-unpin", compact=True, tooltip="Close this pinned result")
            else:
                yield Button("📌 Pin", id="r-pin", compact=True,
                             tooltip="Keep this result in its own tab: running again won't replace it")
            yield Button("⤓ Export…", id="r-export", compact=True, tooltip="CSV, TSV, JSON, XML, HTML, Markdown, SQL")
            yield Button("⋯", id="r-more", compact=True, tooltip="Open value (V) · Copy as INSERTs")
            yield Button("🔍 Value", id="r-value", compact=True, tooltip="Open the selected value (V): "
                                                                          "long text, JSON, map shapes, binary")
            yield Button("⧉ INSERTs", id="r-inserts", compact=True)
        if self.edit:
            yield Static(Text(f" ✎ {self.edit['table']} is editable: Enter changes a cell, ✓ Apply saves",
                              style="green"), classes="r-note")
        with ContentSwitcher(initial="r-gridview", classes="rswitch"):
            yield RGrid(zebra_stripes=True, cursor_type="cell", classes="rgrid", id="r-gridview")
            with Vertical(id="r-formview"):
                with Horizontal(classes="toolbar"):
                    yield Button("◀ Prev", id="rf-prev", compact=True)
                    yield Static("", id="rf-pos", classes="pageinfo")
                    yield Button("Next ▶", id="rf-next", compact=True)
                yield DataTable(cursor_type="row", zebra_stripes=True, id="rf-table")
            with VerticalScroll(id="r-statsview"):
                yield Static(stats_view(self.stats), id="r-statstext")
            with VerticalScroll(id="r-mapview"):
                yield Static("", id="r-maptext")
            with Vertical(id="r-chartview"):
                with Horizontal(classes="toolbar"):
                    yield Button("▮ Bars", id="rc-bars", compact=True)
                    yield Button("∿ Line", id="rc-line", compact=True)
                    yield Button("", id="rc-col", compact=True, tooltip="Which number column to draw")
                with VerticalScroll(id="rc-scroll"):
                    yield Static("", id="r-charttext")

    @property
    def grid(self) -> DataTable:
        return self.query_one("#r-gridview", DataTable)

    def on_mount(self) -> None:
        g = self.grid
        seen: dict[str, int] = {}
        keys = []
        for h in self.headers:  # duplicate column names (SELECT a.id, b.id)
            seen[h] = seen.get(h, 0) + 1
            keys.append(h if seen[h] == 1 else f"{h}_{seen[h]}")
        for h, k in zip(self.headers, keys):
            g.add_column(h, key=k)
        ft = self.query_one("#rf-table", DataTable)
        ft.add_columns("Field", "Value")
        self.fill()
        self.mark_view("r-grid")

    # ----- views -----
    @property
    def geo_cols(self) -> list[int]:
        if not hasattr(self, "_geo_cols"):
            self._geo_cols = [i for i in range(len(self.headers))
                              if any(geometry(r[i]) for r in self.rows[:500] if i < len(r))]
        return self._geo_cols

    @property
    def chart_cols(self) -> tuple:
        if not hasattr(self, "_chart_cols"):
            import chart
            try:
                self._chart_cols = chart.columns(self.headers, [list(r) for r in self.rows])
            except Exception:
                self._chart_cols = (None, [])
        return self._chart_cols

    # ----- pin & compare -----
    @on(Button.Pressed, "#r-pin")
    async def _pin(self) -> None:
        from textual.widgets import TabbedContent
        res = self.app.query_one("#results", TabbedContent)
        _PINS[0] += 1
        k = _PINS[0]
        copy = ResultPane(self.n, self.stmt, self.headers, [tuple(r) for r in self.rows], self.total, self.ms,
                          None, "a pinned copy (read-only)", self.stats, pane_id=f"pin-{k}", title=f"📌 Pin {k}")
        await res.add_pane(copy)
        res.active = f"pin-{k}"
        self.app.notify(f"Pinned as “📌 Pin {k}”: it stays when you run again. ⇄ Compare checks it against "
                        f"another result.", timeout=6)

    @on(Button.Pressed, "#r-unpin")
    def _unpin(self) -> None:
        from textual.widgets import TabbedContent
        res = self.app.query_one("#results", TabbedContent)
        pid = self.id

        async def remove() -> None:      # the app removes the tab: a tab can't wait for its own removal
            await res.remove_pane(pid)
        self.app.run_worker(remove(), group="unpin")

    @on(Button.Pressed, "#r-compare")
    def _compare(self) -> None:
        others = [p for p in self.app.query(ResultPane) if p is not self]
        if not others:
            self.app.notify("Run a query first, then compare its result with this pinned one.", severity="warning")
            return
        if len(others) == 1:
            self.app.push_screen(CompareScreen(self, others[0]))
            return
        from editor_tools import PickScreen

        def picked(pid) -> None:
            other = next((p for p in others if p.id == pid), None)
            if other:
                self.app.push_screen(CompareScreen(self, other))
        self.app.push_screen(PickScreen(f"Compare {self.label_text} with…",
                                        [(p.id, f"{p.label_text} · {p.total} rows · {first_sql_line(p.stmt)}")
                                         for p in others]), picked)

    @on(Button.Pressed, "#r-chart")
    def show_chart(self) -> None:
        if not hasattr(self, "chart_kind"):
            self.chart_kind, self.chart_pick = "bars", 0
        self.draw_chart()
        self.query_one(ContentSwitcher).current = "r-chartview"
        self.mark_view("r-chart")

    @on(Button.Pressed, "#rc-bars, #rc-line")
    def chart_kind_pick(self, event: Button.Pressed) -> None:
        self.chart_kind = "bars" if event.button.id == "rc-bars" else "line"
        self.draw_chart()

    @on(Button.Pressed, "#rc-col")
    def chart_next_col(self) -> None:
        self.chart_pick = (self.chart_pick + 1) % (len(self.chart_cols[1]) + (1 if self.chart_kind == "line" and
                                                                               len(self.chart_cols[1]) > 1 else 0))
        self.draw_chart()

    def draw_chart(self) -> None:
        import chart
        label, nums = self.chart_cols
        rows = [list(self.value_at(r, c) for c in range(len(self.headers))) for r in range(self.nrows())
                if r not in self.deleted]
        w = max(40, (self.size.width or 100) - 6)
        both = self.chart_kind == "line" and self.chart_pick >= len(nums)
        col = nums[min(self.chart_pick, len(nums) - 1)]
        self.query_one("#rc-col", Button).label = "Column: " + ("all" if both else self.headers[col]) + " ▸"
        self.query_one("#rc-bars", Button).set_class(self.chart_kind == "bars", "on")
        self.query_one("#rc-line", Button).set_class(self.chart_kind == "line", "on")
        if self.chart_kind == "bars":
            out = chart.bars(self.headers, rows, label, col, w)
        else:
            h = max(8, min(24, (self.size.height or 30) - 10))
            out = chart.line(self.headers, rows, label, nums if both else [col], w, h)
        self.query_one("#r-charttext", Static).update(out)

    def mark_view(self, bid: str) -> None:
        for b in ("r-grid", "r-form", "r-stats", "r-map", "r-chart"):
            if self.query(f"#{b}"):
                self.query_one(f"#{b}", Button).set_class(b == bid, "on")

    @on(Button.Pressed, "#r-map")
    def show_map(self) -> None:
        items = []
        multi = len(self.geo_cols) > 1
        for r in range(self.nrows()):
            if r in self.deleted:
                continue
            for c in self.geo_cols:
                g = geometry(self.value_at(r, c))
                if g:
                    items.append((f"row {r + 1}" + (f" · {self.headers[c]}" if multi else ""), g[1]))
        w = max(40, (self.size.width or 100) - 8)
        h = max(10, min(40, (self.size.height or 30) - 8))
        self.query_one("#r-maptext", Static).update(plot_many(items, w, h))
        self.query_one(ContentSwitcher).current = "r-mapview"
        self.mark_view("r-map")

    @on(Button.Pressed, "#r-grid")
    def show_grid(self) -> None:
        self.query_one(ContentSwitcher).current = "r-gridview"
        self.mark_view("r-grid")
        self.grid.focus()

    @on(Button.Pressed, "#r-form")
    def show_form(self) -> None:
        self.form_row = min(max(self.grid.cursor_coordinate.row, 0), max(self.nrows() - 1, 0))
        self.query_one(ContentSwitcher).current = "r-formview"
        self.mark_view("r-form")
        self.fill_form()
        self.query_one("#rf-table", DataTable).focus()

    @on(Button.Pressed, "#r-stats")
    def show_stats(self) -> None:
        self.query_one(ContentSwitcher).current = "r-statsview"
        self.mark_view("r-stats")

    def nrows(self) -> int:
        return len(self.rows) + len(self.added)

    def value_at(self, r: int, c: int):
        if r >= len(self.rows):
            new = self.added[r - len(self.rows)]
            return new.get(self.edit["cols"][c])
        return self.changes.get((r, c), self.rows[r][c])

    def fill_form(self) -> None:
        ft = self.query_one("#rf-table", DataTable)
        keep = ft.cursor_coordinate.row if ft.row_count else 0
        ft.clear()
        n = self.nrows()
        if not n:
            self.query_one("#rf-pos", Static).update("  no rows  ")
            return
        r = self.form_row
        for c, h in enumerate(self.headers):
            v = self.value_at(r, c)
            if (r, c) in self.changes:
                shown = Text("NULL" if v is None else plain(v), style=f"bold {design.ORANGE} underline")
            elif v is None:
                shown = Text("NULL", style="dim italic")
            else:
                g = geometry_wkt(v)
                shown = Text(g, style=design.TEAL) if g else Text(plain(v)[:300])
            ft.add_row(Text(h, style=f"bold {design.BLUE}"), shown)
        ft.move_cursor(row=min(keep, ft.row_count - 1))
        state = "  ✕ marked for delete" if r in self.deleted else ("  ＋ new row" if r >= len(self.rows) else "")
        self.query_one("#rf-pos", Static).update(Text(f"  Row {r + 1} of {n}{state}  ", style="bold"))

    @on(Button.Pressed, "#rf-prev")
    def form_prev(self) -> None:
        if self.form_row > 0:
            self.form_row -= 1
            self.fill_form()
            self.grid.move_cursor(row=self.form_row)

    @on(Button.Pressed, "#rf-next")
    def form_next(self) -> None:
        if self.form_row < self.nrows() - 1:
            self.form_row += 1
            self.fill_form()
            self.grid.move_cursor(row=self.form_row)

    @on(DataTable.RowSelected, "#rf-table")
    def form_field_chosen(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.edit_at(self.form_row, event.cursor_row)

    def on_key(self, event: events.Key) -> None:
        if self.query_one(ContentSwitcher).current == "r-formview" and event.key in ("left", "right",
                                                                                    "pageup", "pagedown"):
            (self.form_prev if event.key in ("left", "pageup") else self.form_next)()
            event.stop()

    # ----- grid -----
    def fill(self) -> None:
        g = self.grid
        where = g.cursor_coordinate
        g.clear()
        for r, row in enumerate(self.rows):
            out = []
            for c, v in enumerate(row):
                if r in self.deleted:
                    out.append(Text(plain(v)[:80], style=f"strike {design.RED}"))
                elif (r, c) in self.changes:
                    nv = self.changes[(r, c)]
                    out.append(Text("NULL" if nv is None else plain(nv)[:80], style=f"bold {design.ORANGE} underline"))
                else:
                    gw = geometry_wkt(v) if isinstance(v, (bytes, bytearray)) else None
                    out.append(Text(gw[:79] + ("…" if len(gw) > 79 else ""), style=design.TEAL) if gw else cell(v))
            g.add_row(*out)
        for new in self.added:
            g.add_row(*[Text(str(new.get(self.edit["cols"][c], "")) if self.edit["cols"][c] in new else "(default)",
                             style=design.GREEN if self.edit["cols"][c] in new else f"dim {design.GREEN}")
                        for c in range(len(self.headers))])
        if g.row_count:
            g.move_cursor(row=min(where.row, g.row_count - 1), column=where.column)
        n = len(self.changes) + len(self.deleted) + len(self.added)
        if self.edit:
            ap = self.query_one("#r-apply", Button)
            ap.label = f"✓ Apply ({n})" if n else "✓ Apply"
            ap.disabled = not n
            self.query_one("#r-discard", Button).disabled = not n
            ap.display = self.query_one("#r-discard", Button).display = bool(n)   # only while there is something to save
        if self.query_one(ContentSwitcher).current == "r-formview":
            self.fill_form()

    # ----- editing -----
    def can_edit(self, r: int, c: int, quiet: bool = False) -> bool:
        if not self.edit:
            if not quiet:
                self.app.notify(self.why or "This result can't be edited", severity="warning")
            return False
        if r >= len(self.rows):
            if not quiet:
                self.app.notify("New rows: discard and add again to change them", severity="warning")
            return False
        if self.edit["cols"][c] is None:
            if not quiet:
                self.app.notify(f"{self.headers[c]} is calculated, not a table column, so it can't be edited",
                                severity="warning")
            return False
        return True

    def set_change(self, r: int, c: int, val) -> None:
        self.deleted.discard(r)  # editing a deleted row brings it back
        orig = self.rows[r][c]
        if (val is None and orig is None) or (val is not None and orig is not None and plain(orig) == plain(val)):
            self.changes.pop((r, c), None)
        else:
            self.changes[(r, c)] = val
        self.fill()

    @on(DataTable.CellSelected, "#r-gridview")
    @on(Button.Pressed, "#r-edit")
    def edit_cell(self) -> None:
        r, c = self.grid.cursor_coordinate
        self.edit_at(r, c)

    def edit_at(self, r: int, c: int) -> None:
        if not self.can_edit(r, c):
            return
        cur = self.value_at(r, c)
        col = self.edit["cols"][c]
        if as_json(cur) is not None or geometry(cur) or (isinstance(cur, str) and (len(cur) > 80 or "\n" in cur)):
            self.open_value(r, c)
            return
        from workbench import FormScreen

        def done(res):
            if res is None:
                return
            self.set_change(r, c, None if res.get("__null__") else res["v"])
        self.app.push_screen(FormScreen(f"Edit {self.edit['table']}.{col}",
                                        [("v", col, "new value", "" if cur is None else plain(cur))],
                                        note="Saved to the database only when you press ✓ Apply.",
                                        null_checkbox=True), done)

    @on(Button.Pressed, "#r-value")
    def open_value(self, r: int | None = None, c: int | None = None) -> None:
        if r is None or c is None:
            if self.query_one(ContentSwitcher).current == "r-formview":
                r, c = self.form_row, self.query_one("#rf-table", DataTable).cursor_coordinate.row
            else:
                r, c = self.grid.cursor_coordinate
        if not self.nrows() or c >= len(self.headers):
            return
        v = self.value_at(r, c)
        editable = self.can_edit(r, c, quiet=True) and not geometry(v)
        if editable:
            why = ""
        elif geometry(v) and self.can_edit(r, c, quiet=True):
            why = ("map shapes are changed with SQL, e.g. UPDATE t SET col = ST_GeomFromText('POINT(1 2)') "
                   "WHERE id = …")
        elif self.edit and r >= len(self.rows):
            why = "new rows can't be changed — discard and add again."
        elif self.edit:
            why = f"{self.headers[c]} is calculated, not a table column."
        else:
            why = self.why.replace("read-only: ", "")

        def done(res):
            if not res:
                return
            self.set_change(r, c, None if res.get("null") else res["value"])
        self.app.push_screen(ValueScreen(f"{self.headers[c]} · row {r + 1}", v, editable, why), done)

    @on(RGrid.Menu)
    def cell_menu(self, event: RGrid.Menu) -> None:
        from editor_tools import PickScreen
        r, c = event.row, event.col
        if not self.nrows() or r >= self.nrows():
            return
        ed = self.can_edit(r, c, quiet=True)
        items = [("value", "🔍 Open value in viewer / editor"),
                 ("copy", "⧉ Copy field"), ("copy_q", "⧉ Copy field (quoted for SQL)"),
                 ("row_tab", "⧉ Copy row (tab separated)"), ("row_json", "⧉ Copy row as JSON"),
                 ("row_ins", "⧉ Copy row as INSERT"), ("rows_csv", "⧉ Copy all rows as CSV")]
        if ed:
            items += [("null", "∅ Set field to NULL"), ("upper", "AA Convert text to UPPER case"),
                      ("lower", "aa Convert text to lower case"), ("cap", "Aa Capitalize text"),
                      ("del", "✕ Delete row (mark / unmark)")]
        self.app.push_screen(PickScreen(f"{self.headers[c]} · row {r + 1}", items),
                             lambda k: self.menu_action(k, r, c))

    def menu_action(self, key: str | None, r: int, c: int) -> None:
        from pymysql.converters import escape_item
        if not key:
            return
        v = self.value_at(r, c)
        row = [self.value_at(r, i) for i in range(len(self.headers))]
        table = self.edit["table"] if self.edit else (re.search(r"\bFROM\s+`?(\w+)`?", self.stmt, re.I) or
                                                      [None, "my_table"])[1]
        if key == "value":
            self.open_value(r, c)
        elif key == "copy":
            copy_text(self.app, "" if v is None else plain(v))
            self.app.notify("Copied the field")
        elif key == "copy_q":
            copy_text(self.app, escape_item(v, "utf8mb4"))
            self.app.notify("Copied the field (quoted)")
        elif key == "row_tab":
            copy_text(self.app, "\t".join("" if x is None else plain(x) for x in row))
            self.app.notify("Copied the row")
        elif key == "row_json":
            copy_text(self.app, json.dumps({h: _jsonable(x) for h, x in zip(self.headers, row)}, ensure_ascii=False,
                                           default=str))
            self.app.notify("Copied the row as JSON")
        elif key == "row_ins":
            copy_text(self.app, export_text("sql", self.headers, [row], table))
            self.app.notify("Copied the row as an INSERT")
        elif key == "rows_csv":
            copy_text(self.app, export_text("csv", self.headers, [[self.value_at(i, j) for j in range(len(self.headers))]
                                                                   for i in range(self.nrows())]))
            self.app.notify(f"Copied {self.nrows()} rows as CSV")
        elif key == "null":
            self.set_change(r, c, None)
        elif key in ("upper", "lower", "cap"):
            if v is None or not isinstance(v, str):
                self.app.notify("That field isn't text", severity="warning")
                return
            self.set_change(r, c, v.upper() if key == "upper" else v.lower() if key == "lower" else
                            " ".join(w[:1].upper() + w[1:].lower() for w in v.split(" ")))
        elif key == "del":
            self.grid.move_cursor(row=r)
            self.delete_row()

    @on(Button.Pressed, "#r-del")
    def delete_row(self) -> None:
        r = self.form_row if self.query_one(ContentSwitcher).current == "r-formview" else self.grid.cursor_coordinate.row
        if r >= len(self.rows):
            self.added.pop(r - len(self.rows))
        elif r in self.deleted:
            self.deleted.discard(r)
        else:
            self.deleted.add(r)
            for k in [k for k in self.changes if k[0] == r]:
                self.changes.pop(k)
        self.fill()

    @on(Button.Pressed, "#r-add")
    def add_row(self) -> None:
        from workbench import FormScreen
        cols = [c for c in self.edit["cols"] if c]
        fields = [(c, c, "leave empty for the default", "") for c in cols]

        def done(res):
            if res is None:
                return
            vals = {k: v for k, v in res.items() if k in cols and v != ""}
            if not vals:
                self.app.notify("Type at least one value", severity="warning")
                return
            self.added.append(vals)
            self.fill()
        self.app.push_screen(FormScreen(f"New row in {self.edit['table']}", fields,
                                        note="Empty fields get the column's default (e.g. AUTO_INCREMENT id)."), done)

    @on(Button.Pressed, "#r-discard")
    def discard(self) -> None:
        self.changes.clear()
        self.deleted.clear()
        self.added.clear()
        self.fill()

    def statements(self) -> list[tuple[str, list, str]]:
        """(sql with %s, args, readable sql) for every pending change."""
        import db
        import engines
        e = self.edit
        eng = e.get("engine", "mysql")
        qn = (lambda n: engines.quote(eng, n)) if eng != "mysql" else db.q
        t = engines.qualified(eng, e.get("schema"), e["table"]) if eng != "mysql" else f"{db.q(e['db'])}.{db.q(e['table'])}"
        one = " LIMIT 1" if eng == "mysql" else ""
        out = []

        def where(r):
            keys = list(e["pk"].items())
            return (" AND ".join(f"{qn(k)} = %s" for k, _ in keys), [self.rows[r][i] for _, i in keys],
                    " AND ".join(f"{qn(k)} = {db.lit(self.rows[r][i])}" for k, i in keys))
        for r in sorted({k[0] for k in self.changes}):
            sets = [(e["cols"][c], v) for (rr, c), v in sorted(self.changes.items()) if rr == r]
            w, wa, ws = where(r)
            out.append((f"UPDATE {t} SET " + ", ".join(f"{qn(k)} = %s" for k, _ in sets) + f" WHERE {w}{one}",
                        [v for _, v in sets] + wa,
                        f"UPDATE {t} SET " + ", ".join(f"{qn(k)} = {db.lit(v)}" for k, v in sets) +
                        f" WHERE {ws}{one};"))
        for r in sorted(self.deleted):
            w, wa, ws = where(r)
            out.append((f"DELETE FROM {t} WHERE {w}{one}", wa, f"DELETE FROM {t} WHERE {ws}{one};"))
        for new in self.added:
            ks = list(new)
            out.append((f"INSERT INTO {t} (" + ", ".join(map(qn, ks)) + ") VALUES (" +
                        ", ".join(["%s"] * len(ks)) + ")", [new[k] for k in ks],
                        f"INSERT INTO {t} (" + ", ".join(map(qn, ks)) + ") VALUES (" +
                        ", ".join(db.lit(new[k]) for k in ks) + ");"))
        return out

    @on(Button.Pressed, "#r-apply")
    def apply(self) -> None:
        from workbench import ConfirmScreen
        stmts = self.statements()
        if not stmts:
            return
        shown = "\n".join(s for _, _, s in stmts[:25]) + (f"\n… and {len(stmts) - 25} more" if len(stmts) > 25 else "")

        def go(yes):
            if yes:
                self.run_apply(stmts)
        self.app.push_screen(ConfirmScreen(f"Apply {len(stmts)} change(s) to {self.edit['table']}?",
                                           shown + "\n\nAll run together: if one fails, none are saved.",
                                           "Apply"), go)

    def run_apply(self, stmts) -> None:
        import db
        import engines
        if self.edit.get("engine", "mysql") != "mysql":
            opener = lambda: engines.open_conn(db.ACTIVE, db.password(), self.edit["db"])  # noqa: E731
        else:
            opener = lambda: db.conn(self.edit["db"])  # noqa: E731
        try:
            with opener() as c:
                try:
                    c.begin()
                    with c.cursor() as cur:
                        for sql, args, shown in stmts:
                            n = cur.execute(sql, args)
                            if n == 0 and shown.startswith("DELETE"):
                                raise RuntimeError(f"No row matched (someone changed it?): {shown}")
                    c.commit()
                except Exception:
                    c.rollback()
                    raise
        except Exception as e:
            msg = e.args[1] if len(getattr(e, "args", ())) > 1 else str(e)
            if "Lock wait timeout" in str(msg):
                msg += " — your editor has an open transaction holding these rows: ✓ Commit or ↶ Rollback first."
            self.app.notify(f"Nothing was saved. {msg}", severity="error", timeout=12)
            return
        for (r, col), v in self.changes.items():
            self.rows[r][col] = v
        self.rows = [row for i, row in enumerate(self.rows) if i not in self.deleted]
        n_add = len(self.added)
        self.changes.clear()
        self.deleted.clear()
        self.added.clear()
        self.fill()
        self.app.notify(f"✓ Saved {len(stmts)} change(s) to {self.edit['table']}"
                        + (" — run the query again to see new rows' ids" if n_add else ""))

    @on(Button.Pressed, "#r-export")
    def export(self) -> None:
        from editor_tools import PickScreen
        table = self.edit["table"] if self.edit else (re.search(r"\bFROM\s+`?(\w+)`?", self.stmt, re.I) or
                                                      [None, "result"])[1]
        rows = [[self.value_at(i, j) for j in range(len(self.headers))] for i in range(len(self.rows))]

        def picked(fmt):
            if not fmt:
                return

            def save(path: str) -> None:
                if not path.lower().endswith("." + fmt):
                    path += "." + fmt
                Path(path).write_text(export_text(fmt, self.headers, rows, table))
                self.app.notify(f"Saved {len(rows)} rows to {Path(path).name}")
            self.app.finder("save", save, f"Save the result as {fmt.upper()}", f"{table}.{fmt}")
        self.app.push_screen(PickScreen(f"Export {len(rows)} row(s) as…", EXPORTS), picked)

    @on(Button.Pressed, "#r-more")
    def more_menu(self) -> None:
        items = [("value", "🔍 Open the selected value   V"), ("inserts", "⧉ Copy all rows as INSERT statements")]
        if self.edit:
            items.insert(0, ("edit", "✎ Edit the selected cell   Enter"))

        def picked(k) -> None:
            if k == "value":
                self.open_value()
            elif k == "inserts":
                self.as_inserts()
            elif k == "edit":
                self.edit_cell()
        self.app.push_screen(PickScreen("Result", items), picked)

    @on(Button.Pressed, "#r-inserts")
    def as_inserts(self) -> None:
        table = self.edit["table"] if self.edit else (re.search(r"\bFROM\s+`?(\w+)`?", self.stmt, re.I) or
                                                      [None, "my_table"])[1]
        copy_text(self.app, export_text("sql", self.headers, self.rows, table))
        self.app.notify(f"Copied {len(self.rows)} INSERT rows to the clipboard")


_PINS = [0]


def first_sql_line(stmt: str, width: int = 60) -> str:
    line = " ".join(stmt.split())
    return line if len(line) <= width else line[:width - 1] + "…"


def _cell(v) -> str:
    return "NULL" if v is None else str(v)


def compare_rows(a_rows, b_rows):
    """(same, only in A, only in B) — rows compared whole; duplicates counted."""
    from collections import Counter
    ca = Counter(tuple(_cell(v) for v in r) for r in a_rows)
    cb = Counter(tuple(_cell(v) for v in r) for r in b_rows)
    return sum((ca & cb).values()), list((ca - cb).elements()), list((cb - ca).elements())


class CompareScreen(ModalScreen[None]):
    """Two results side by side: how many rows match, and the rows only one of them has."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]

    def __init__(self, a: "ResultPane", b: "ResultPane") -> None:
        super().__init__()
        self.a, self.b = a, b

    def compose(self) -> ComposeResult:
        a, b = self.a, self.b
        same, only_a, only_b = compare_rows(a.rows, b.rows)
        with Vertical(classes="dialog", id="cmp-dialog"):
            yield Static(Text(f"{a.label_text}  ⇄  {b.label_text}", style="bold"))
            yield Static(Text.assemble(("A  ", f"bold {design.CORAL}"), (first_sql_line(a.stmt, 400) + "\n", design.MUTED),
                                       ("B  ", f"bold {design.BLUE}"), (first_sql_line(b.stmt, 400), design.MUTED)))
            if not only_a and not only_b and a.headers == b.headers:
                verdict = Text(f"✓ The same rows ({same})", style=f"bold {design.GREEN}")
            else:
                verdict = Text.assemble((f"{same} rows in both · ", design.TEXT),
                                        (f"{len(only_a)} only in A", f"bold {design.CORAL}"), (" · ", design.MUTED),
                                        (f"{len(only_b)} only in B", f"bold {design.BLUE}"))
            yield Static(verdict, id="cmp-verdict")
            notes = []
            if a.headers != b.headers:
                notes.append(f"The columns differ: A has {', '.join(a.headers)}; B has {', '.join(b.headers)}.")
            for side, p in (("A", a), ("B", b)):
                if p.total > len(p.rows):
                    notes.append(f"{side} shows only its first {len(p.rows)} of {p.total} rows; only those are compared.")
            if notes:
                yield Static(Text("\n".join(notes), style=design.YELLOW))
            with Horizontal(id="cmp-sides"):
                for side, rows, colour, head in (("A", only_a, design.CORAL, a.headers),
                                                 ("B", only_b, design.BLUE, b.headers)):
                    with Vertical(classes="cmp-side"):
                        yield Static(Text(f"Only in {side} ({len(rows)})", style=f"bold {colour}"))
                        t = DataTable(zebra_stripes=True, cursor_type="row", id=f"cmp-{side.lower()}")
                        t.add_columns(*head)
                        for r in rows[:1000]:
                            t.add_row(*(r + ("",) * (len(head) - len(r)))[:len(head)])
                        yield t
            with Horizontal(classes="buttons"):
                yield Button("Close", variant="primary", id="cmp-close")

    @on(Button.Pressed, "#cmp-close")
    def _close(self) -> None:
        self.dismiss(None)
