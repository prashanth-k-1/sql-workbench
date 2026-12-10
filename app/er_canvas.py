"""ER diagram canvas: table boxes you can drag with the mouse (or move with the arrow keys),
joined by relationship lines that follow them, like Workbench's EER diagram. Box positions
are saved per connection + database in er_layout.json."""

from __future__ import annotations

import json
from pathlib import Path

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.geometry import Size
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget

import design

from paths import DATA
LAYOUT_FILE = DATA / "er_layout.json"


def load_layout(key: str) -> dict:
    try:
        return json.loads(LAYOUT_FILE.read_text()).get(key, {})
    except (OSError, ValueError):
        return {}


def save_layout(key: str, pos: dict) -> None:
    try:
        data = json.loads(LAYOUT_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    data[key] = pos
    LAYOUT_FILE.write_text(json.dumps(data, indent=1))


class Box:
    def __init__(self, name: str, cols: list[tuple[str, str, str]]) -> None:
        self.name = name
        self.cols = cols                      # (tag, name, type)
        self.w = max([len(name) + 6] + [4 + len(n) + 1 + len(t) for _, n, t in cols]) + 2
        self.h = len(cols) + 3                # top border, title, separator… actually: top, title row in border, cols, bottom
        self.x = 0
        self.y = 0

    @property
    def height(self) -> int:
        return len(self.cols) + 2

    def contains(self, x: int, y: int) -> bool:
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.height

    def col_row(self, col: str) -> int:
        for i, (_, n, _) in enumerate(self.cols):
            if n == col:
                return self.y + 1 + i
        return self.y + 1


class ERCanvas(Widget, can_focus=True):
    """Draws the boxes and lines; drag a box (anywhere on it) to move it."""

    ALLOW_SELECT = False

    BINDINGS = [
        Binding("tab", "pick(1)", "Next table", show=False),
        Binding("shift+tab", "pick(-1)", "Previous table", show=False),
        Binding("left", "nudge(-1,0)", show=False), Binding("right", "nudge(1,0)", show=False),
        Binding("up", "nudge(0,-1)", show=False), Binding("down", "nudge(0,1)", show=False),
        Binding("shift+left", "nudge(-6,0)", show=False), Binding("shift+right", "nudge(6,0)", show=False),
        Binding("shift+up", "nudge(0,-3)", show=False), Binding("shift+down", "nudge(0,3)", show=False),
    ]

    DEFAULT_CSS = """
    ERCanvas { width: auto; height: auto; }
    """

    class Moved(Message):
        pass

    def __init__(self, key: str, **kw) -> None:
        super().__init__(**kw)
        self.key = key
        self.boxes: dict[str, Box] = {}
        self.fks: list[dict] = []
        self.drag: tuple[str, int, int] | None = None
        self.selected: str | None = None
        self._lines: list[list[tuple[str, Style]]] = []

    # ----- data -----
    def set_model(self, tables: dict[str, list[tuple[str, str, str]]], fks: list[dict], wrap: int,
                  relayout: bool = False) -> None:
        old = {n: (b.x, b.y) for n, b in self.boxes.items()}
        saved = {} if relayout else self.stored_layout()
        self.boxes = {n: Box(n, cols) for n, cols in tables.items()}
        self.fks = [f for f in fks if f["table"] in self.boxes and f["ref_table"] in self.boxes]
        auto = self.auto_positions(wrap)
        for n, b in self.boxes.items():
            p = saved.get(n) or (None if relayout else old.get(n)) or auto[n]
            b.x, b.y = int(p[0]), int(p[1])
        if relayout:
            self.save()
        self.redraw()

    def auto_positions(self, wrap: int) -> dict[str, tuple[int, int]]:
        """Parents (referenced tables) first, children next to them, wrapping at the window width."""
        order, seen = [], set()
        parents = {f["ref_table"] for f in self.fks}
        for t in sorted(self.boxes, key=lambda t: (t not in parents, t)):
            if t not in seen:
                order.append(t)
                seen.add(t)
                for f in self.fks:
                    if f["ref_table"] == t and f["table"] not in seen:
                        order.append(f["table"])
                        seen.add(f["table"])
        pos, x, y, row_h = {}, 2, 1, 0
        for t in order:
            b = self.boxes[t]
            if x > 2 and x + b.w > wrap:
                x, y, row_h = 2, y + row_h + 2, 0
            pos[t] = (x, y)
            x += b.w + 8
            row_h = max(row_h, b.height)
        return pos

    def stored_layout(self) -> dict:
        return load_layout(self.key)

    def save(self) -> None:
        save_layout(self.key, {n: [b.x, b.y] for n, b in self.boxes.items()})

    # ----- drawing -----
    def redraw(self) -> None:
        if not self.boxes:
            self._lines = []
            self.styles.width = 10
            self.styles.height = 1
            self.refresh()
            return
        W = max(b.x + b.w for b in self.boxes.values()) + 4
        H = max(b.y + b.height for b in self.boxes.values()) + 2
        blank = Style(color=design.TEXT, bgcolor=design.NAVY_PANEL)
        grid = [[(" ", blank) for _ in range(W)] for _ in range(H)]

        def put(x, y, ch, st):
            if 0 <= y < H and 0 <= x < W:
                old = grid[y][x][0]
                if old in "─│┌┐└┘┼├┤┬┴" and ch in "─│" and old != ch:
                    ch = "┼"
                grid[y][x] = (ch, st)

        line = Style(color=design.LAVENDER, bgcolor=design.NAVY_PANEL)
        for f in self.fks:
            child, parent = self.boxes[f["table"]], self.boxes[f["ref_table"]]
            y1, y2 = child.col_row(f["column"]), parent.col_row(f["ref_column"])
            if child is parent:      # a table pointing at itself: a small loop on its right
                x0 = child.x + child.w
                for x in range(x0, x0 + 3):
                    put(x, y1, "─", line)
                    put(x, y2, "─", line)
                for y in range(min(y1, y2) + 1, max(y1, y2)):
                    put(x0 + 3, y, "│", line)
                put(x0 + 3, min(y1, y2), "┐", line)
                put(x0 + 3, max(y1, y2), "┘", line)
                put(x0, y1, "●", line)
                continue
            if parent.x >= child.x + child.w:          # parent to the right
                xa, xb = child.x + child.w, parent.x - 1
            elif child.x >= parent.x + parent.w:       # parent to the left
                xa, xb = child.x - 1, parent.x + parent.w
            else:                                      # overlapping columns: go round the right side
                xa, xb = child.x + child.w, parent.x + parent.w
            if not (child.x < parent.x + parent.w and parent.x < child.x + child.w):
                mid = (xa + xb) // 2           # in the gap between the two boxes
            else:
                mid = max(child.x + child.w, parent.x + parent.w) + 3
            step = 1 if mid >= xa else -1
            for x in range(xa, mid, step):
                put(x, y1, "─", line)
            step = 1 if xb >= mid else -1
            for x in range(mid, xb + step, step):
                put(x, y2, "─", line)
            for y in range(min(y1, y2), max(y1, y2) + 1):
                put(mid, y, "│", line)
            if y1 != y2:
                down = y2 > y1
                put(mid, y1, ("┐" if down else "┘") if mid > xa else ("┌" if down else "└"), line)
                put(mid, y2, ("└" if down else "┌") if xb > mid else ("┘" if down else "┐"), line)
            else:
                put(mid, y1, "─", line)
            put(xa, y1, "●", Style(color=design.PINK, bgcolor=design.NAVY_PANEL, bold=True))
            put(xb, y2, "▶" if xb >= mid else "◀", Style(color=design.ORANGE, bgcolor=design.NAVY_PANEL, bold=True))

        fill = Style(color=design.TEXT, bgcolor=design.PANEL_HI)
        for n, b in self.boxes.items():
            sel = n == self.selected or (self.drag and self.drag[0] == n)
            edge = Style(color=design.ORANGE if sel else design.BLUE, bgcolor=design.PANEL_HI, bold=sel)
            title = Style(color=design.ON_ACCENT, bgcolor=design.ORANGE if sel else design.BLUE, bold=True)
            # title bar
            label = f" ⊞ {n} "
            for i in range(b.w):
                put(b.x + i, b.y, label[i] if i < len(label) else " ", title)
            for r, (tag, cname, ctype) in enumerate(b.cols):
                y = b.y + 1 + r
                put(b.x, y, "│", edge)
                put(b.x + b.w - 1, y, "│", edge)
                tag_st = Style(color=design.YELLOW if tag == "PK" else design.PINK, bgcolor=design.PANEL_HI, bold=True)
                body = f"{tag:<2} {cname} "
                for i in range(1, b.w - 1):
                    put(b.x + i, y, " ", fill)
                for i, ch in enumerate(body):
                    if 1 + i < b.w - 1:
                        put(b.x + 1 + i, y, ch, tag_st if i < 2 else fill)
                for i, ch in enumerate(ctype):
                    x = b.x + 1 + len(body) + i
                    if x < b.x + b.w - 1:
                        put(x, y, ch, Style(color=design.MUTED, bgcolor=design.PANEL_HI))
            yb = b.y + 1 + len(b.cols)
            put(b.x, yb, "└", edge)
            for i in range(1, b.w - 1):
                put(b.x + i, yb, "─", edge)
            put(b.x + b.w - 1, yb, "┘", edge)
        self._lines = grid
        self.styles.width = W
        self.styles.height = H
        self.refresh(layout=True)

    def get_content_width(self, container: Size, viewport: Size) -> int:
        return len(self._lines[0]) if self._lines else 10

    def get_content_height(self, container: Size, viewport: Size, width: int) -> int:
        return len(self._lines) or 1

    def render_line(self, y: int) -> Strip:
        if y >= len(self._lines):
            return Strip.blank(self.size.width)
        segs, run, st = [], "", None
        for ch, s in self._lines[y]:
            if s is st:
                run += ch
            else:
                if run:
                    segs.append(Segment(run, st))
                run, st = ch, s
        if run:
            segs.append(Segment(run, st))
        return Strip(segs)

    # ----- mouse -----
    def box_at(self, x: int, y: int) -> str | None:
        for n, b in reversed(list(self.boxes.items())):
            if b.contains(x, y):
                return n
        return None

    def on_mouse_down(self, event: events.MouseDown) -> None:
        n = self.box_at(event.x, event.y)
        self.focus()
        if n:
            b = self.boxes[n]
            self.drag = (n, event.x - b.x, event.y - b.y)
            self.selected = n
            # draw the dragged box on top
            self.boxes[n] = self.boxes.pop(n)
            self.capture_mouse()
            self.redraw()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self.drag:
            return
        n, dx, dy = self.drag
        b = self.boxes[n]
        nx, ny = max(0, event.x - dx), max(0, event.y - dy)
        if (nx, ny) != (b.x, b.y):
            b.x, b.y = nx, ny
            self.redraw()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self.drag:
            self.drag = None
            self.release_mouse()
            self.save()
            self.redraw()
            self.post_message(self.Moved())

    # ----- keyboard -----
    def action_pick(self, step: int) -> None:
        names = list(self.boxes)
        if not names:
            return
        i = names.index(self.selected) if self.selected in names else -1
        self.selected = names[(i + step) % len(names)]
        self.redraw()
        b = self.boxes[self.selected]
        self.scroll_to_region_safe(b)

    def scroll_to_region_safe(self, b: Box) -> None:
        from textual.geometry import Region
        try:
            self.scroll_to_region(Region(b.x, b.y, b.w, b.height), animate=False)
        except Exception:
            pass

    def action_nudge(self, dx: int, dy: int) -> None:
        if not self.selected:
            self.action_pick(1)
            return
        b = self.boxes[self.selected]
        b.x, b.y = max(0, b.x + dx), max(0, b.y + dy)
        self.save()
        self.redraw()


def legend() -> Text:
    return Text.assemble(("PK", f"bold {design.YELLOW}"), " primary key   ", ("FK", f"bold {design.PINK}"),
                         " links to another table   ", ("●", f"bold {design.PINK}"), "──",
                         ("▶", f"bold {design.ORANGE}"), " many rows → one row   ",
                         ("drag a table to move it · Tab picks one · arrows nudge it", design.MUTED))
