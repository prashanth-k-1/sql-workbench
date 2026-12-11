"""“What does this query do?” — a statement explained step by step in plain English.

The steps follow the order the database really works in (FROM → JOIN → WHERE → GROUP BY → HAVING →
SELECT → DISTINCT → ORDER BY → LIMIT), which is not the order you write them. Nothing here writes
SQL for you: it only describes the statement you already have.
"""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

import design

DIALECTS = {"mysql": "mysql", "postgres": "postgres", "sqlserver": "tsql", "sqlite": "sqlite"}
AGG = {"count": "the number of", "sum": "the total of", "avg": "the average of", "min": "the smallest",
       "max": "the largest"}


def _sql(e, dialect: str) -> str:
    import re
    if e is None:
        return ""
    out = e.sql(dialect=dialect)
    return re.sub(r"\bNOT (\S+) IS NULL\b", r"\1 IS NOT NULL", out)   # read it the way people write it


def _name(t) -> str:
    """customers c → “customers (called c)”."""
    from sqlglot import exp
    if isinstance(t, exp.Subquery):
        return f"the sub-query result{f' (called {t.alias})' if t.alias else ''}"
    base = t.name if hasattr(t, "name") else str(t)
    alias = t.alias if getattr(t, "alias", "") else ""
    return f"{base}" + (f" (called {alias})" if alias and alias != base else "")


def _column_words(e, dialect: str) -> str:
    from sqlglot import exp
    inner = e.this if isinstance(e, exp.Alias) else e
    label = f" — shown as “{e.alias}”" if isinstance(e, exp.Alias) else ""
    if isinstance(inner, exp.Star):
        return "every column" + label
    if isinstance(inner, exp.Count) and isinstance(inner.this, exp.Star):
        return "how many rows" + label
    if isinstance(inner, exp.Count):
        what = inner.this
        if isinstance(what, exp.Distinct):
            return f"how many different {_sql(what.expressions[0], dialect)} values" + label
        return f"how many rows have a {_sql(what, dialect)}" + label
    if isinstance(inner, exp.AggFunc):
        key = inner.key.lower()
        if key in AGG:
            return f"{AGG[key]} {_sql(inner.this, dialect)}" + label
    if isinstance(inner, exp.Window):
        return f"{_sql(inner, dialect)} (a window function: it looks at neighbouring rows without grouping them)" + label
    if isinstance(inner, exp.Case):
        return f"a value picked by CASE tests" + label
    if isinstance(inner, exp.Column):
        return _sql(inner, dialect) + label
    return f"the calculation {_sql(inner, dialect)}" + label


def _select_steps(sel, dialect: str, depth: int = 0) -> list[str]:
    from sqlglot import exp
    steps: list[str] = []
    w = sel.args
    # WITH blocks first
    with_ = w.get("with_") or w.get("with")
    if with_:
        for cte in with_.expressions:
            steps.append(f"First it builds a temporary result named “{cte.alias}”:")
            steps += ["    " + s for s in _select_steps(cte.this, dialect, depth + 1)]
    frm = w.get("from_") or w.get("from")
    if frm:
        src = frm.this
        if isinstance(src, exp.Subquery):
            steps.append(f"It starts from a sub-query{f' called {src.alias}' if src.alias else ''}:")
            steps += ["    " + s for s in _select_steps(src.this, dialect, depth + 1)]
        else:
            steps.append(f"It starts with the rows of {_name(src)}.")
    for j in w.get("joins") or []:
        side = (j.args.get("side") or "").upper()
        kind = (j.args.get("kind") or "").upper()
        on_ = j.args.get("on")
        target = _name(j.this)
        if side == "LEFT":
            steps.append(f"It adds {target}, matching rows where {_sql(on_, dialect)}. Every row from the left "
                         f"side is kept; where nothing matches, the columns from {j.this.alias or j.this.name} "
                         f"are empty (NULL).")
        elif side == "RIGHT":
            steps.append(f"It adds {target}, matching rows where {_sql(on_, dialect)}, keeping every row of "
                         f"{target} even without a match.")
        elif kind == "CROSS" or on_ is None and not j.args.get("using"):
            steps.append(f"It pairs every row with every row of {target} (a cross join).")
        else:
            cond = _sql(on_, dialect) if on_ is not None else "the shared columns"
            steps.append(f"It joins {target}, keeping only pairs of rows where {cond}.")
    where = w.get("where")
    if where:
        sub = " (this uses a sub-query)" if where.find(exp.Subquery, exp.Select) is not None else ""
        steps.append(f"It keeps only the rows where {_sql(where.this, dialect)}{sub}.")
    group = w.get("group")
    if group:
        cols = ", ".join(_sql(g, dialect) for g in group.expressions)
        steps.append(f"It puts the rows into groups — one group for each different {cols}.")
    having = w.get("having")
    if having:
        steps.append(f"It keeps only the groups where {_sql(having.this, dialect)}.")
    cols = sel.expressions
    if cols:
        listed = "; ".join(_column_words(c, dialect) for c in cols)
        per = " for each group" if group else (" as one summary row" if any(
            isinstance(c.this if isinstance(c, exp.Alias) else c, exp.AggFunc) for c in cols) else "")
        steps.append(f"It shows{per}: {listed}.")
    if w.get("distinct"):
        steps.append("DISTINCT then removes repeated rows, so each combination appears once.")
    order = w.get("order")
    if order:
        parts = []
        for o in order.expressions:
            parts.append(f"{_sql(o.this, dialect)} ({'biggest/latest first' if o.args.get('desc') else 'smallest/earliest first'})")
        steps.append("It sorts the result by " + ", then ".join(parts) + ".")
    limit = w.get("limit")
    if limit:
        off = w.get("offset")
        skip = f" after skipping {_sql(off.expression, dialect)}" if off else ""
        steps.append(f"It keeps only the first {_sql(limit.expression, dialect)} row(s){skip}.")
    return steps


def explain(sql: str, engine: str = "mysql") -> list[str]:
    """Plain-English steps for one statement (or a short message if it can't be read)."""
    import sqlglot
    from sqlglot import exp
    dialect = DIALECTS.get(engine, "mysql")
    sql = sql.strip().rstrip(";")
    if not sql:
        return ["Put the cursor inside a statement (or select one) first."]
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except Exception as e:
        first = str(e).splitlines()[0][:160]
        return ["This statement couldn't be read, so it can't be explained yet.",
                f"The parser stopped here: {first}",
                "Run it to see the database's own error message and a hint."]
    if isinstance(tree, (exp.Alias, exp.Column, exp.Identifier, exp.Literal)):
        return [f"This doesn't start with a SQL command, so it can't be explained. A statement starts with a verb "
                f"such as SELECT, INSERT, UPDATE or DELETE."]
    if isinstance(tree, exp.Union):
        kind = "UNION ALL (keeps repeats)" if not tree.args.get("distinct") else "UNION (removes repeats)"
        return (["It runs two queries and stacks their rows with " + kind + ".", "The first query:"] +
                ["    " + s for s in explain(_sql(tree.left, dialect), engine)] + ["The second query:"] +
                ["    " + s for s in explain(_sql(tree.right, dialect), engine)])
    if isinstance(tree, exp.Select):
        return _select_steps(tree, dialect)
    if isinstance(tree, exp.Insert):
        target = _sql(tree.this, dialect)
        src = tree.expression
        if isinstance(src, exp.Select):
            return [f"It adds new rows to {target}, taken from this query:"] + \
                   ["    " + s for s in _select_steps(src, dialect)]
        n = len(src.expressions) if isinstance(src, exp.Values) else 1
        return [f"It adds {n} new row(s) to {target}.",
                "The values are matched to the listed columns in order; unlisted columns get their default."]
    if isinstance(tree, exp.Update):
        sets = ", ".join(_sql(e, dialect) for e in tree.expressions)
        where = tree.args.get("where")
        return [f"It changes rows of {_sql(tree.this, dialect)}: {sets}.",
                f"Only rows where {_sql(where.this, dialect)} are changed." if where else
                "⚠ There is no WHERE, so EVERY row of the table is changed."]
    if isinstance(tree, exp.Delete):
        where = tree.args.get("where")
        return [f"It deletes rows from {_sql(tree.this, dialect)}.",
                f"Only rows where {_sql(where.this, dialect)} are deleted." if where else
                "⚠ There is no WHERE, so EVERY row of the table is deleted."]
    if isinstance(tree, exp.Create):
        kind = (tree.args.get("kind") or "").lower()
        name = _sql(tree.this.this if isinstance(tree.this, exp.Schema) else tree.this, dialect)
        out = [f"It creates a new {kind or 'object'} called {name}."]
        if isinstance(tree.this, exp.Schema):
            cols = [c for c in tree.this.expressions if isinstance(c, exp.ColumnDef)]
            if cols:
                out.append("Columns: " + ", ".join(f"{c.name} ({_sql(c.args.get('kind'), dialect) or '?'})"
                                                   for c in cols) + ".")
        if tree.args.get("exists"):
            out.append("IF NOT EXISTS: if it already exists, nothing happens (no error).")
        return out
    if isinstance(tree, exp.Drop):
        return [f"It permanently removes the {(tree.args.get('kind') or 'object').lower()} "
                f"{_sql(tree.this, dialect)} and everything in it."]
    if isinstance(tree, exp.Alter):
        return [f"It changes the structure of {_sql(tree.this, dialect)}: "
                + "; ".join(_sql(a, dialect) for a in tree.args.get("actions") or []) + "."]
    if isinstance(tree, exp.Use):
        return [f"It switches to the database {_sql(tree.this, dialect)}, so later statements use its tables."]
    return [f"It's a {tree.key.upper()} statement. A step-by-step explanation is available for SELECT, INSERT, "
            "UPDATE, DELETE, CREATE, DROP and ALTER."]


class ExplainQueryScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]
    DEFAULT_CSS = """
    ExplainQueryScreen { align: center middle; }
    #xq-dialog { width: 100; max-width: 95%; height: auto; max-height: 85%; }
    #xq-scroll { height: auto; max-height: 30; }
    """

    def __init__(self, sql: str, engine: str) -> None:
        super().__init__()
        self.sql, self.engine = sql, engine

    def compose(self) -> ComposeResult:
        steps = explain(self.sql, self.engine)
        body = Text()
        n = 0
        for s in steps:
            if s.startswith("    "):
                body.append("      " + s.strip() + "\n", style=design.MUTED)
            else:
                n += 1
                body.append(f"{n}. ", style=f"bold {design.ORANGE}")
                body.append(s + "\n")
        with Vertical(classes="dialog", id="xq-dialog"):
            yield Static(Text("🧭 What does this query do?", style="bold"))
            yield Static(Text(self.sql.strip()[:400], style=design.MUTED))
            with VerticalScroll(id="xq-scroll"):
                yield Static(body)
            yield Static(Text("The steps follow the order the database works in, which differs from the order "
                              "you write the clauses.", style=design.MUTED))
            with Horizontal(classes="buttons"):
                yield Button("Close", id="xq-close", variant="primary")

    @on(Button.Pressed, "#xq-close")
    def do_close_explain(self) -> None:
        self.dismiss(None)
