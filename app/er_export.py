"""Save the ER diagram as a picture: SVG (drawn here, vector), PNG or PDF (SVG converted by rsvg-convert).

Uses the same box positions and line routes as the on-screen canvas, so the file looks like what you
arranged — on a white page, the way Workbench exports its diagrams."""

from __future__ import annotations

import shutil
import subprocess
from html import escape

CW, CH = 9.0, 20.0          # one character cell in pixels
PAD = 24
FONT = "Menlo, 'SF Mono', Consolas, monospace"
INK, MUTED, EDGE, TITLE, LINE, PK, FK, BG, BOX = (
    "#1F2430", "#6B7280", "#3B82F6", "#2563EB", "#7C6BD6", "#B7791F", "#D53F8C", "#FFFFFF", "#F7F9FC")


def converter() -> str | None:
    from paths import tool
    found = tool("rsvg-convert")
    return found if shutil.which(found) else None


def formats() -> list[tuple[str, str]]:
    out = [("svg", "SVG picture (.svg) — sharp at any size")]
    if converter():
        out = [("png", "PNG image (.png)"), ("pdf", "PDF document (.pdf)")] + out
    return out


def routes(boxes: dict, fks: list[dict]) -> list[list[tuple[float, float]]]:
    """Each relationship as a list of cell-coordinate points, same routing as the canvas."""
    out = []
    for f in fks:
        child, parent = boxes[f["table"]], boxes[f["ref_table"]]
        y1, y2 = child.col_row(f["column"]) + .5, parent.col_row(f["ref_column"]) + .5
        if child is parent:
            x0 = child.x + child.w
            out.append([(x0, y1), (x0 + 3, y1), (x0 + 3, y2), (x0, y2)])
            continue
        if parent.x >= child.x + child.w:
            xa, xb = child.x + child.w, parent.x
        elif child.x >= parent.x + parent.w:
            xa, xb = child.x, parent.x + parent.w
        else:
            xa, xb = child.x + child.w, parent.x + parent.w
        if not (child.x < parent.x + parent.w and parent.x < child.x + child.w):
            mid = (xa + xb) / 2
        else:
            mid = max(child.x + child.w, parent.x + parent.w) + 3
        out.append([(xa, y1), (mid, y1), (mid, y2), (xb, y2)])
    return out


def svg(boxes: dict, fks: list[dict], title: str = "") -> str:
    if not boxes:
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="300" height="80"><rect width="100%" height="100%" '
                f'fill="{BG}"/><text x="20" y="45" font-family="{FONT}" font-size="14" fill="{MUTED}">'
                'No tables</text></svg>')
    W = max(b.x + b.w for b in boxes.values()) + 5
    H = max(b.y + b.height for b in boxes.values()) + 2
    top = 40 if title else 0
    width, height = W * CW + 2 * PAD, H * CH + 2 * PAD + top

    def X(x):
        return PAD + x * CW

    def Y(y):
        return PAD + top + y * CH

    p = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
         f'viewBox="0 0 {width:.0f} {height:.0f}" font-family="{FONT}" font-size="13">',
         f'<rect width="100%" height="100%" fill="{BG}"/>',
         '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
         f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{LINE}"/></marker></defs>']
    if title:
        p.append(f'<text x="{PAD}" y="{PAD + 16}" font-size="18" font-weight="bold" fill="{INK}">'
                 f'{escape(title)}</text>')
    for pts in routes(boxes, fks):
        d = " ".join(f"{X(x):.1f},{Y(y):.1f}" for x, y in pts)
        p.append(f'<polyline points="{d}" fill="none" stroke="{LINE}" stroke-width="1.6" '
                 'marker-end="url(#arrow)"/>')
        x, y = pts[0]
        p.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="3.5" fill="{FK}"/>')
    for n, b in boxes.items():
        x, y, w, h = X(b.x), Y(b.y), b.w * CW, (len(b.cols) + 1) * CH + 8
        p.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="5" fill="{BOX}" '
                 f'stroke="{EDGE}" stroke-width="1.4"/>')
        p.append(f'<path d="M{x:.1f},{y + CH:.1f} V{y + 5:.1f} Q{x:.1f},{y:.1f} {x + 5:.1f},{y:.1f} '
                 f'H{x + w - 5:.1f} Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + 5:.1f} V{y + CH:.1f} Z" fill="{TITLE}"/>')
        p.append(f'<text x="{x + CW:.1f}" y="{y + CH * .72:.1f}" font-weight="bold" fill="#FFFFFF">'
                 f'⊞ {escape(n)}</text>')
        for r, (tag, cname, ctype) in enumerate(b.cols):
            ty = Y(b.y + 1 + r) + CH * .72
            if tag:
                p.append(f'<text x="{x + CW:.1f}" y="{ty:.1f}" font-weight="bold" '
                         f'fill="{PK if tag == "PK" else FK}">{escape(tag)}</text>')
            p.append(f'<text x="{x + CW * 4:.1f}" y="{ty:.1f}" fill="{INK}">{escape(cname)}</text>')
            p.append(f'<text x="{x + CW * (5 + len(cname)):.1f}" y="{ty:.1f}" fill="{MUTED}">'
                     f'{escape(ctype)}</text>')
    p.append("</svg>")
    return "\n".join(p)


def save(path: str, fmt: str, boxes: dict, fks: list[dict], title: str = "") -> str:
    """Write the diagram; returns the path written. Raises RuntimeError with a readable reason."""
    if not path.lower().endswith("." + fmt):
        path += "." + fmt
    text = svg(boxes, fks, title)
    if fmt == "svg":
        with open(path, "w") as f:
            f.write(text)
        return path
    tool = converter()
    if not tool:
        raise RuntimeError("PNG/PDF need rsvg-convert (brew install librsvg). SVG works without it.")
    args = [tool, "-f", fmt, "-o", path] + (["-z", "2"] if fmt == "png" else [])
    r = subprocess.run(args, input=text.encode(), capture_output=True, timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "rsvg-convert failed")
    return path


def show_picture(app, boxes: dict, fks: list[dict], title: str, stem: str) -> None:
    """Draw the diagram as a sharp picture (real fonts, smooth lines) and open it in Preview."""
    import tempfile
    import os
    folder = os.path.join(tempfile.gettempdir(), "sql-practice-diagrams")
    os.makedirs(folder, exist_ok=True)
    fmt = "pdf" if converter() else "svg"
    try:
        out = save(os.path.join(folder, f"{stem}.{fmt}"), fmt, boxes, fks, title)
    except Exception as e:
        app.notify(f"Couldn't draw the picture: {e}", severity="error")
        return
    r = subprocess.run(["open", out], capture_output=True, text=True)
    if r.returncode:
        app.notify(f"Couldn't open it: {r.stderr.strip()}", severity="error")
    else:
        app.notify("Opened the diagram as a picture — zoom in Preview; ⤓ Export saves a copy")
