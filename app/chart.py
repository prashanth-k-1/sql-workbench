"""Charts from a result: bars or a line, drawn with block characters right in the window.

The chart picks a label column (the first text/date column) and the number columns; you can switch
between a bar chart and a line chart and choose which number column to draw.
"""

from __future__ import annotations

import datetime as dt
import decimal

from rich.text import Text

import design

COLOURS = [design.ORANGE, design.BLUE, design.GREEN, design.LAVENDER, design.YELLOW, design.CORAL]
BLOCKS = " ▏▎▍▌▋▊▉█"


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float, decimal.Decimal)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return None
    return None


def columns(headers: list[str], rows: list) -> tuple[int | None, list[int]]:
    """(label column, number columns). Number columns hold numbers in (nearly) every row."""
    nums, label = [], None
    sample = rows[:500]
    for i, _h in enumerate(headers):
        vals = [r[i] for r in sample if i < len(r) and r[i] is not None]
        if vals and sum(1 for v in vals if _num(v) is not None) >= 0.9 * len(vals) and not all(
                isinstance(v, str) for v in vals):
            nums.append(i)
        elif label is None and vals:
            label = i
    if label is None and len(nums) > 1 and all(isinstance(r[nums[0]], int) for r in sample if r[nums[0]] is not None):
        label = nums.pop(0)        # an id-like first column labels the bars
    return label, nums


def _label(v) -> str:
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()[:16]
    return "∅" if v is None else str(v)


def _fmt(x: float) -> str:
    if abs(x) >= 1_000_000:
        return f"{x / 1_000_000:.1f}M"
    if abs(x) >= 10_000:
        return f"{x / 1000:.1f}k"
    return f"{x:,.2f}".rstrip("0").rstrip(".") if x != int(x) else f"{int(x):,}"


def bars(headers, rows, label: int | None, col: int, width: int = 80, limit: int = 40) -> Text:
    data = [(_label(r[label]) if label is not None else str(n + 1), _num(r[col])) for n, r in enumerate(rows[:limit])]
    data = [(l, v) for l, v in data if v is not None]
    if not data:
        return Text("No numbers to draw in this column.", style=design.MUTED)
    lw = min(24, max(len(l) for l, _ in data))
    top = max(abs(v) for _, v in data) or 1
    room = max(10, width - lw - 14)
    out = Text()
    out.append(f"{headers[col]}" + (f" by {headers[label]}" if label is not None else "") + "\n\n", style="bold")
    for l, v in data:
        units = abs(v) / top * room * 8
        full, part = divmod(int(round(units)), 8)
        out.append(f"{l[:lw]:>{lw}} ", style=design.MUTED)
        out.append("█" * full + (BLOCKS[part] if part else ""), style=design.CORAL if v < 0 else COLOURS[0])
        out.append(f" {_fmt(v)}\n")
    if len(rows) > limit:
        out.append(f"\n(first {limit} of {len(rows)} rows)", style=design.MUTED)
    return out


def line(headers, rows, label: int | None, cols: list[int], width: int = 80, height: int = 14) -> Text:
    series = []
    for c in cols[:4]:
        vals = [_num(r[c]) for r in rows]
        series.append((headers[c], vals))
    allv = [v for _, vs in series for v in vs if v is not None]
    if len(allv) < 2:
        return Text("A line needs at least two numbers.", style=design.MUTED)
    lo, hi = min(allv), max(allv)
    span = (hi - lo) or 1
    n = len(rows)
    plot_w = max(10, width - 12)
    grid = [[" "] * plot_w for _ in range(height)]
    owner = [[-1] * plot_w for _ in range(height)]
    points: list[tuple[int, int, int]] = []
    for si, (_name, vals) in enumerate(series):
        prev = None
        for i, v in enumerate(vals):
            if v is None:
                prev = None
                continue
            x = round(i * (plot_w - 1) / max(1, n - 1))
            y = height - 1 - round((v - lo) / span * (height - 1))
            if prev:                                   # join the points with a line of dots
                px, py = prev
                steps = max(x - px, abs(y - py), 1)
                for k in range(steps + 1):
                    xx = round(px + (x - px) * k / steps)
                    yy = round(py + (y - py) * k / steps)
                    if grid[yy][xx] != "●":
                        grid[yy][xx], owner[yy][xx] = "·", si
            points.append((x, y, si))
            prev = (x, y)
    for x, y, si in points:                            # the real values on top
        grid[y][x], owner[y][x] = "●", si
    out = Text()
    out.append("  ".join(f"● {name}" for name, _ in series) + "\n\n", style="bold")
    for row_i, row in enumerate(grid):
        val = hi - span * row_i / (height - 1)
        out.append(f"{_fmt(val):>9} ┤" if row_i in (0, height // 2, height - 1) else " " * 9 + " │", style=design.MUTED)
        for x, ch in enumerate(row):
            out.append(ch, style=COLOURS[owner[row_i][x] % len(COLOURS)] if owner[row_i][x] >= 0 else "")
        out.append("\n")
    out.append(" " * 10 + "└" + "─" * plot_w + "\n", style=design.MUTED)
    if label is not None and rows:
        first, last = _label(rows[0][label]), _label(rows[-1][label])
        gap = max(1, plot_w - len(first) - len(last))
        out.append(" " * 11 + first + " " * gap + last + "\n", style=design.MUTED)
    return out
