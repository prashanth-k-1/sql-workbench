"""The SQL course: lessons from zero, each followed by exercises that check themselves.

A lesson is a short page in plain words with a small example on a *different* table than its
exercises, so reading it never hands you an answer. Progress (lessons finished, exercises solved,
a daily streak) is kept in prefs and shown on the 📊 Progress page.
"""

from __future__ import annotations

import datetime as dt
import re

from rich.table import Table
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Markdown, Static

import design
import prefs

# id, title, exercise ids, lesson text (Markdown)
LESSONS = [
    ("l1", "Your first SELECT", ["b0", "b1", "b2"], """
A database keeps data in **tables**: rows (one per thing) and columns (one per fact about it).

You read a table with `SELECT`. After `SELECT` come the columns you want, then `FROM` and the table:

```sql
SELECT title, year FROM movies;
```

`*` means *every column*. A statement ends with `;`.

**Try it:** the practice tables are `customers`, `products`, `orders` and `order_items`.
Write your query in the editor, keep the cursor in it and press **✔ Check**.
"""),
    ("l2", "Picking rows with WHERE", ["b3", "b4"], """
`WHERE` keeps only the rows that pass a test:

```sql
SELECT * FROM movies WHERE year > 2010;
SELECT * FROM movies WHERE language = 'Telugu';
```

- Numbers are written as they are; **text goes in single quotes**.
- Comparisons: `=`, `<>` (not equal), `<`, `>`, `<=`, `>=`.
- Join tests with `AND` (both must pass) or `OR` (either one).
"""),
    ("l3", "Sorting and LIMIT", ["b5", "b6"], """
Rows come back in no guaranteed order. `ORDER BY` sorts them:

```sql
SELECT title, rating FROM movies ORDER BY rating DESC;
```

`ASC` (the default) is smallest first, `DESC` is biggest first.
`LIMIT n` keeps only the first *n* rows — sort first, then limit, to get a "top n".
"""),
    ("l4", "Patterns, lists and ranges", ["b7", "b8", "b9"], """
Three handy tests for `WHERE`:

- `LIKE` matches a text pattern. `%` stands for "anything", `_` for exactly one character:
  `WHERE title LIKE 'The%'`
- `IN (…)` matches any value in a list: `WHERE language IN ('Hindi', 'Tamil')`
- `BETWEEN a AND b` matches a range, both ends included:
  `WHERE year BETWEEN 2000 AND 2009`. Dates are written `'YYYY-MM-DD'`.
"""),
    ("l5", "Missing values and DISTINCT", ["b10", "b11"], """
A missing value is `NULL` — not zero, not empty text: *unknown*.
Because it's unknown, `= NULL` is never true. Test it with `IS NULL` or `IS NOT NULL`.

`SELECT DISTINCT column …` removes repeated rows from the result, so each value shows once.
"""),
    ("l6", "Calculated columns", ["c1", "c2"], """
A column in `SELECT` can be a calculation, and `AS` gives it a name:

```sql
SELECT title, minutes / 60 AS hours FROM movies;
```

`ROUND(value, 2)` rounds to 2 decimals. `CASE` picks a value by a test:

```sql
SELECT title,
       CASE WHEN minutes > 150 THEN 'long' ELSE 'normal' END AS length
FROM movies;
```
"""),
    ("l7", "Totals", ["a1", "a2", "a6"], """
Aggregate functions turn many rows into one number:
`COUNT(*)` (how many rows), `SUM(col)`, `AVG(col)`, `MIN(col)`, `MAX(col)`.

```sql
SELECT COUNT(*), AVG(rating) FROM movies;
```

Several totals can sit in one `SELECT`, separated by commas.
"""),
    ("l8", "GROUP BY and HAVING", ["a3", "a4", "a5"], """
`GROUP BY col` makes one result row per value of `col`, and the totals are worked out per group:

```sql
SELECT language, COUNT(*) FROM movies GROUP BY language;
```

`WHERE` filters rows *before* grouping, so it can't test a total.
To filter groups by their total, use `HAVING` after `GROUP BY`:
`… GROUP BY language HAVING COUNT(*) > 5`.
"""),
    ("l9", "Joining tables", ["j1", "j2"], """
Data is split over tables that point at each other: `orders.customer_id` holds a `customers.id`.
`JOIN … ON …` puts matching rows side by side:

```sql
SELECT m.title, d.name
FROM movies m
JOIN directors d ON d.id = m.director_id;
```

`m` and `d` are short names (aliases) so you can write `m.title`.
Only rows that have a match on both sides come back.
"""),
    ("l10", "LEFT JOIN: keeping rows without a match", ["j3", "j4"], """
`LEFT JOIN` keeps **every** row of the left table, even with no match on the right.
Where there's no match, the right table's columns are `NULL`.

That makes two classic questions easy:
- *count including zero*: `COUNT(right_table.id)` counts only real matches;
- *who has none*: `WHERE right_table.id IS NULL`.
"""),
    ("l11", "Several tables at once", ["j5"], """
Joins chain: `A JOIN B ON … JOIN C ON … JOIN D ON …`.
Follow the arrows: customers → orders → order_items → products.

Then group and total as usual. Multiplying inside `SUM` (for example price × quantity)
adds up the money per group.
"""),
    ("l12", "Sub-queries", ["s1", "s2"], """
A query in brackets can be used as a value inside another query:

```sql
SELECT title FROM movies
WHERE rating > (SELECT AVG(rating) FROM movies);
```

A **correlated** sub-query refers to the outer row — it is worked out once per outer row,
for example "the best rating *in this movie's language*".
"""),
    ("l13", "Indexes and speed", ["i1"], """
Without an index MySQL reads **every row** to find matches (a full scan).
An index is a sorted list of one column's values that points to the rows — like a book's index.

```sql
CREATE INDEX idx_movies_year ON movies (year);
```

`EXPLAIN SELECT …` shows whether a query can use an index (`possible_keys`, `key`).
Indexes speed up searching but slow down writing a little, so add them where you search.
"""),
]
LESSON_OF = {ex: lid for lid, _t, exs, _x in LESSONS for ex in exs}
COURSE_IDS = [ex for _l, _t, exs, _x in LESSONS for ex in exs]


# ---------------- progress & streak ----------------

def solved() -> dict:
    return prefs.get("practice", {}) or {}


def is_done(ex_id: str) -> bool:
    return bool(solved().get(ex_id, {}).get("done"))


def lesson_progress(lid: str) -> tuple[int, int]:
    exs = next(e for i, _t, e, _x in LESSONS if i == lid)
    return sum(1 for e in exs if is_done(e)), len(exs)


def record_success(today: dt.date | None = None) -> dict:
    """Count today towards the streak (call after a correct answer). Returns the streak record."""
    today = today or dt.date.today()
    s = dict(prefs.get("streak", {}) or {})
    last = dt.date.fromisoformat(s["last"]) if s.get("last") else None
    if last != today:
        s["count"] = s.get("count", 0) + 1 if last == today - dt.timedelta(days=1) else 1
        s["last"] = today.isoformat()
        days = (s.get("days") or [])[-59:] + [today.isoformat()]
        s["days"] = days
    s["best"] = max(s.get("best", 0), s.get("count", 0))
    prefs.set("streak", s)
    return s


def streak_now(today: dt.date | None = None) -> int:
    """The streak as it stands today (0 if yesterday was missed)."""
    today = today or dt.date.today()
    s = prefs.get("streak", {}) or {}
    if not s.get("last"):
        return 0
    last = dt.date.fromisoformat(s["last"])
    return s.get("count", 0) if (today - last).days <= 1 else 0


# ---------------- screens ----------------

class LessonScreen(ModalScreen[str | None]):
    """One lesson page. Returns "start" to jump to its first unsolved exercise."""
    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]
    DEFAULT_CSS = """
    LessonScreen { align: center middle; }
    #ls-dialog { width: 90; max-width: 95%; height: 85%; }
    #ls-scroll { height: 1fr; }
    """

    def __init__(self, lid: str) -> None:
        super().__init__()
        self.lid = lid

    def compose(self) -> ComposeResult:
        i = [l[0] for l in LESSONS].index(self.lid)
        _lid, title, exs, text = LESSONS[i]
        done, total = lesson_progress(self.lid)
        with Vertical(classes="dialog", id="ls-dialog"):
            yield Static(Text.assemble((f"Lesson {i + 1} of {len(LESSONS)} · ", design.MUTED), (title, "bold"),
                                       (f"   ·   {done}/{total} exercises done", design.GREEN if done == total else
                                        design.MUTED)))
            with VerticalScroll(id="ls-scroll"):
                # Textual drops the space after an inline `code` span, so lessons show keywords in bold
                yield Markdown(re.sub(r"(?<!`)`([^`\n]+)`(?!`)", r"**\1**", text.strip()))
            with Horizontal(classes="buttons"):
                yield Button("◀ Previous", id="ls-prev", disabled=i == 0)
                yield Button("Next ▶", id="ls-next", disabled=i == len(LESSONS) - 1)
                yield Button("Start the exercises", id="ls-start", variant="primary")
                yield Button("Close", id="ls-close")

    @on(Button.Pressed, "#ls-start")
    def do_start_lesson(self) -> None:
        self.dismiss("start")

    @on(Button.Pressed, "#ls-close")
    def do_close_lesson(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#ls-prev, #ls-next")
    def do_move_lesson(self, event: Button.Pressed) -> None:
        ids = [l[0] for l in LESSONS]
        i = ids.index(self.lid) + (1 if event.button.id == "ls-next" else -1)
        self.dismiss(f"lesson:{ids[i]}")


class ProgressScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]
    DEFAULT_CSS = """
    ProgressScreen { align: center middle; }
    #pg-dialog { width: 96; max-width: 95%; height: 85%; }
    #pg-scroll { height: 1fr; }
    """

    def compose(self) -> ComposeResult:
        import interview
        with Vertical(classes="dialog", id="pg-dialog"):
            yield Static(Text("📊 Your progress", style="bold"))
            with VerticalScroll(id="pg-scroll"):
                yield Static(self.summary())
                yield Static(self.lessons_table())
                yield Static(interview.progress_table())
            with Horizontal(classes="buttons"):
                yield Button("Close", id="pg-close", variant="primary")

    def summary(self) -> Text:
        n = sum(1 for e in COURSE_IDS if is_done(e))
        lessons_done = sum(1 for l in LESSONS if lesson_progress(l[0])[0] == len(l[2]))
        s = prefs.get("streak", {}) or {}
        pct = round(100 * n / len(COURSE_IDS))
        bar_w = 40
        filled = round(bar_w * n / len(COURSE_IDS))
        return Text.assemble(
            ("Course  ", "bold"), ("█" * filled, design.GREEN), ("░" * (bar_w - filled), design.LINE),
            (f"  {pct}%\n", "bold"),
            (f"{lessons_done}/{len(LESSONS)} lessons finished · {n}/{len(COURSE_IDS)} exercises solved\n", design.MUTED),
            ("🔥 Streak: ", "bold"), (f"{streak_now()} day(s)", design.ORANGE),
            (f"   best {s.get('best', 0)} · solve one exercise a day to keep it going\n", design.MUTED),
            self.calendar(), "\n")

    def calendar(self) -> Text:
        """The last 4 weeks, one square per day: filled where you solved something."""
        days = set((prefs.get("streak", {}) or {}).get("days") or [])
        today = dt.date.today()
        out = Text("Last 28 days  ", style=design.MUTED)
        for i in range(27, -1, -1):
            d = (today - dt.timedelta(days=i)).isoformat()
            out.append("■ " if d in days else "□ ", style=design.GREEN if d in days else design.LINE)
        return out

    def lessons_table(self) -> Table:
        t = Table.grid(padding=(0, 2))
        t.add_column(width=3)
        t.add_column()
        t.add_column(justify="right")
        t.add_row("", Text("Lessons", style=f"bold {design.BLUE}"), "")
        for i, (lid, title, exs, _x) in enumerate(LESSONS, 1):
            done, total = lesson_progress(lid)
            mark = ("✓", design.GREEN) if done == total else (("◐", design.YELLOW) if done else ("○", design.MUTED))
            t.add_row(Text(mark[0], style=mark[1]), Text(f"{i}. {title}"), Text(f"{done}/{total}", style=design.MUTED))
        t.add_row("", "", "")
        return t

    @on(Button.Pressed, "#pg-close")
    def do_close_lesson(self) -> None:
        self.dismiss(None)
