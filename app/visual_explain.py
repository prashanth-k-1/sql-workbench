"""Visual Explain: MySQL's JSON query plan drawn as boxes and arrows (like Workbench).

Data flows UP: the boxes at the bottom read the tables, each ▲ arrow carries rows to the step
above, and the top box is the result you get. Box colours say how good each table access is."""

from __future__ import annotations

import json
import re

from rich.text import Text

import design

GOOD, OK, MEH, BAD, STEP = design.GREEN, design.YELLOW, design.ORANGE, design.RED, design.BLUE

LEGEND = [(GOOD, "index lookup (fast)"), (OK, "index range"), (MEH, "full index scan / temp table"),
          (BAD, "full table scan"), (STEP, "join / filter / sort / group")]


def _rows(n: dict, analyze: bool) -> str:
    if analyze and "actual_rows" in n:
        r = n["actual_rows"]
        loops = n.get("actual_loops", 1)
        return f"{r:g} row{'s' if r != 1 else ''}" + (f" ×{loops}" if loops and loops != 1 else "")
    if "estimated_rows" in n:
        r = n["estimated_rows"]
        return f"~{r:g} row{'s' if r != 1 else ''}"
    return ""


def describe(n: dict, analyze: bool) -> tuple[str, list[str], str]:
    """(colour, lines, kind) for one plan step."""
    at = n.get("access_type", "")
    op = n.get("operation", "?")
    tbl = n.get("table_name", "")
    alias = n.get("alias")
    name = tbl + (f" ({alias})" if alias and alias != tbl else "")
    lines: list[str] = []
    if at == "table":
        if tbl.startswith("<"):
            colour, title = MEH, "Scan temporary table"
        else:
            colour, title = BAD, "Full table scan"
        lines = [title, name]
    elif at == "index":
        kind = n.get("index_access_type", "")
        idx = n.get("index_name", "")
        if kind == "index_lookup":
            colour, title = GOOD, "Index lookup" + (" (covering)" if n.get("covering") else "")
        elif "range" in kind:
            colour, title = OK, "Index range scan"
        else:
            colour, title = MEH, "Full index scan"
        lines = [title, name, f"key: {idx}" + (f"  ({n['lookup_condition']})" if n.get("lookup_condition") else "")]
    elif at == "filter":
        colour = STEP
        lines = ["Filter", n.get("condition", "")]
    elif at == "join":
        colour = STEP
        alg = n.get("join_algorithm", "").replace("_", " ")
        lines = [f"{n.get('join_type', 'join').capitalize()}", f"({alg})" if alg else ""]
    elif at == "sort":
        colour = design.PINK
        lines = ["Sort", ", ".join(n.get("sort_fields", []))]
    elif "aggregate" in at:
        colour = design.TEAL
        lines = ["Group / aggregate", "using a temporary table" if "temp" in at else ""]
    elif at == "limit":
        colour = STEP
        lines = [op]
    else:
        colour = STEP
        lines = [op]
    cost = n.get("estimated_total_cost")
    stat = _rows(n, analyze)
    if analyze and "actual_last_row_ms" in n:
        stat += f" · {n['actual_last_row_ms']:.2f} ms"
    elif cost is not None:
        stat += f" · cost {cost:.2f}"
    lines.append(stat.strip(" ·"))
    return colour, [x for x in lines if x], at


class Block:
    def __init__(self, lines: list[Text], width: int, anchor: int) -> None:
        self.lines, self.width, self.anchor = lines, width, anchor


def _pad(t: Text, w: int) -> Text:
    t = t.copy()
    if t.cell_len < w:
        t.append(" " * (w - t.cell_len))
    return t


def box(lines: list[str], colour: str, maxw: int = 34) -> Block:
    body = []
    for i, s in enumerate(lines):
        if len(s) > maxw:
            s = s[:maxw - 1] + "…"
        body.append((s, f"bold {colour}" if i == 0 else (design.TEXT if i == 1 else design.MUTED)))
    w = max(len(s) for s, _ in body) + 2
    out = [Text("╭" + "─" * w + "╮", style=colour)]
    for s, st in body:
        t = Text("│ ", style=colour)
        t.append(s.ljust(w - 2), style=st)
        t.append(" │", style=colour)
        out.append(t)
    bottom = "╰" + "─" * w + "╯"
    return Block(out + [Text(bottom, style=colour)], w + 2, (w + 2) // 2)


def layout(n: dict, analyze: bool) -> Block:
    colour, lines, _ = describe(n, analyze)
    me = box(lines, colour)
    kids = [layout(k, analyze) for k in n.get("inputs", [])]
    if not kids:
        return me
    gap = 3
    # children side by side
    height = max(len(k.lines) for k in kids)
    anchors, x = [], 0
    row_lines = [Text() for _ in range(height)]
    for i, k in enumerate(kids):
        for j in range(height):
            piece = k.lines[j] if j < len(k.lines) else Text("")
            row_lines[j].append_text(_pad(piece, k.width))
            if i < len(kids) - 1:
                row_lines[j].append(" " * gap)
        anchors.append(x + k.anchor)
        x += k.width + gap
    kids_w = x - gap
    centre = (anchors[0] + anchors[-1]) // 2
    left = centre - me.anchor
    shift = max(0, -left)
    left += shift
    anchors = [a + shift for a in anchors]
    width = max(left + me.width, kids_w + shift)
    out: list[Text] = []
    for t in me.lines[:-1]:
        out.append(_pad(Text(" " * left) + t, width))
    bottom = me.lines[-1].plain
    pc = me.anchor
    out.append(_pad(Text(" " * left) + Text(bottom[:pc] + "┬" + bottom[pc + 1:], style=me.lines[-1].style), width))
    # connector rows: a bar joining the children, then an ▲ with row counts over each child
    bar = [" "] * width
    pcol = left + pc
    if len(anchors) == 1:
        bar[anchors[0]] = "│"
        if pcol != anchors[0]:
            lo, hi = sorted((pcol, anchors[0]))
            for i in range(lo, hi + 1):
                bar[i] = "─"
            bar[pcol] = "┘" if pcol > anchors[0] else "└"
            bar[anchors[0]] = "┌" if pcol > anchors[0] else "┐"
    else:
        for i in range(anchors[0], anchors[-1] + 1):
            bar[i] = "─"
        for a in anchors:
            bar[a] = "┬"
        bar[anchors[0]] = "┌"
        bar[anchors[-1]] = "┐"
        bar[pcol] = "┼" if pcol in anchors[1:-1] else "┴"
    out.append(Text("".join(bar), style=design.MUTED))
    arrows = Text(" " * width)
    for k, a, child in zip(kids, anchors, n.get("inputs", [])):
        label = "▲ " + _rows(child, analyze)
        arrows = arrows[:a] + Text(label, style=f"bold {design.MUTED}") + arrows[a + len(label):]
    out.append(_pad(arrows, width))
    for t in row_lines:
        out.append(_pad(Text(" " * shift) + t, width))
    return Block(out, width, pcol)


def render(plan_json: str, analyze: bool = False) -> Text:
    try:
        j = json.loads(plan_json)
    except ValueError:
        return Text("Couldn't read the plan.", style="red")
    root = j.get("query_plan", j)
    if "inputs" not in root and "operation" not in root:
        return Text("This plan has no steps to draw (a statement without tables?).", style="dim")
    top = {"operation": "Result", "access_type": "result", "inputs": [root]}
    for k in ("actual_rows", "estimated_rows", "actual_loops"):
        if k in root:
            top[k] = root[k]
    b = layout_result(top, analyze)
    out = Text(no_wrap=True, overflow="ignore")
    for colour, line in verdict(plan_json, analyze):
        out.append("Verdict: ", style=f"bold {colour}")
        out.append(line + "\n", style=colour)
    out.append("\n")
    for line in b.lines:
        out.append_text(line)
        out.append("\n")
    out.append("\n")
    for colour, label in LEGEND:
        out.append("■ ", style=colour)
        out.append(label + "    ", style=design.MUTED)
    out.append("\nRead it bottom-up: tables at the bottom, each ▲ carries rows up to the next step.",
               style=design.MUTED)
    if analyze:
        out.append("\nNumbers are real (EXPLAIN ANALYZE ran the query): rows × loops, and time until the last row.",
                   style=design.MUTED)
    else:
        out.append("\nNumbers are MySQL's estimates (~rows, cost). Visual Explain Analyze shows the real ones.",
                   style=design.MUTED)
    return out


def layout_result(top: dict, analyze: bool) -> Block:
    """Like layout(), but the top box is the plain 'Result' box."""
    real = layout
    rows = _rows(top, analyze)

    def patched(n, a):
        if n is top:
            colour = design.LAVENDER
            me = box(["Result"] + ([rows] if rows else []), colour)
            kid = real(n["inputs"][0], a)
            return _stack(me, [kid], [n["inputs"][0]], a)
        return real(n, a)
    return patched(top, analyze)


def _stack(me: Block, kids: list[Block], children: list[dict], analyze: bool) -> Block:
    k = kids[0]
    left = max(0, k.anchor - me.anchor)
    shift = max(0, me.anchor - k.anchor)
    width = max(left + me.width, k.width + shift)
    out = [_pad(Text(" " * left) + t, width) for t in me.lines[:-1]]
    bottom = me.lines[-1].plain
    out.append(_pad(Text(" " * left) + Text(bottom[:me.anchor] + "┬" + bottom[me.anchor + 1:],
                                            style=me.lines[-1].style), width))
    a = k.anchor + shift
    out.append(_pad(Text(" " * a + "│", style=design.MUTED), width))
    out.append(_pad(Text(" " * a) + Text("▲ " + _rows(children[0], analyze), style=f"bold {design.MUTED}"), width))
    for t in k.lines:
        out.append(_pad(Text(" " * shift) + t, width))
    return Block(out, width, left + me.anchor)


def _walk(n: dict, parent: dict | None = None):
    yield n, parent
    for k in n.get("inputs", []) or []:
        yield from _walk(k, n)


def _cols_in(cond: str, table: str, alias: str | None) -> list[str]:
    names = []
    for m in re.finditer(r"`?(\w+)`?\.`?(\w+)`?\s*(=|<|>|<=|>=|between|in|like)", cond or "", re.I):
        if m.group(1) in (table, alias) and m.group(2) not in names:
            names.append(m.group(2))
    return names


def verdict(plan_json: str, analyze: bool = False) -> list[tuple[str, str]]:
    """[(colour, sentence)] — what the plan means, in one or two lines."""
    try:
        j = json.loads(plan_json)
    except ValueError:
        return []
    root = j.get("query_plan", j)
    out: list[tuple[str, str]] = []
    scans, small = [], []
    for n, parent in _walk(root):
        at = n.get("access_type", "")
        rows = n.get("actual_rows" if analyze and "actual_rows" in n else "estimated_rows", 0) or 0
        if at == "table" and not n.get("table_name", "<").startswith("<"):
            t, alias = n.get("table_name", ""), n.get("alias")
            cond = (parent or {}).get("condition", "") if (parent or {}).get("access_type") == "filter" else ""
            if parent and parent.get("access_type") == "join":
                cond = parent.get("join_condition", "") or parent.get("condition", "") or cond
            cols = _cols_in(cond, t, alias)
            (scans if rows >= 100 else small).append((t, rows, cols))
        elif at == "sort" and rows >= 1000:
            out.append((MEH, f"Sorting ~{rows:g} rows. An index on the ORDER BY column(s) can hand rows over "
                             f"already sorted."))
        elif "aggregate" in at and "temp" in at and rows >= 1000:
            out.append((MEH, "GROUP BY builds a temporary table. An index on the grouped column(s) lets MySQL "
                             "group while reading."))
    for t, rows, cols in scans:
        if cols:
            out.insert(0, (BAD, f"⚠ Full table scan of {t} (~{rows:g} rows) to find matches on {', '.join(cols)}. "
                                f"An index on {t}({', '.join(cols)}) would let MySQL jump straight to them."))
        else:
            out.insert(0, (BAD, f"⚠ Full table scan of {t} (~{rows:g} rows). Fine if you need every row; if you "
                                f"filter it, index the column(s) in your WHERE/JOIN."))
    if not out:
        if small and not scans:
            out.append((GOOD, "✓ Only small tables are read in full — at this size that's the fastest way."))
        else:
            out.append((GOOD, "✓ Good plan: every table is reached through an index."))
    return out
