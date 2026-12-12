"""Editor helpers for sql: statement splitting, autocomplete, result grids,
SQL formatting and the query history / snippets store."""

from __future__ import annotations

import json
import re
import time

import design
from pathlib import Path

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, Label, OptionList, Static, TabPane
from textual.widgets.option_list import Option

from paths import DATA as HERE
HISTORY = HERE / "history.jsonl"
SNIPPETS = HERE / "snippets.json"

# =====================================================================
#  Splitting a script into statements (quotes, comments, DELIMITER)
# =====================================================================

_DELIM_RE = re.compile(r"[ \t]*DELIMITER[ \t]+(\S+)[ \t]*(?:\r?\n|$)", re.I)
_LEAD_COMMENTS = re.compile(r"\A(?:\s+|--[^\n]*(?:\n|\Z)|#[^\n]*(?:\n|\Z)|/\*(?!\+).*?\*/)*", re.S)


def strip_leading_comments(s: str) -> str:
    return s[_LEAD_COMMENTS.match(s).end():]


def split_sql(text: str) -> list[tuple[int, int, str]]:
    """[(start, end, statement)] — offsets into text, delimiter not included."""
    out: list[tuple[int, int, str]] = []
    delim, i, n, start = ";", 0, len(text), 0

    def flush(a: int, b: int) -> None:
        s = text[a:b]
        if strip_leading_comments(s).strip():
            out.append((a, b, s.strip()))

    while i < n:
        if i == 0 or text[i - 1] == "\n":
            m = _DELIM_RE.match(text, i)
            if m:
                flush(start, i)
                delim, i = m.group(1), m.end()
                start = i
                continue
        c = text[i]
        if c in "'\"`":
            i += 1
            while i < n:
                if text[i] == "\\" and c != "`":
                    i += 2
                    continue
                if text[i] == c:
                    if i + 1 < n and text[i + 1] == c:  # doubled quote
                        i += 2
                        continue
                    break
                i += 1
            i += 1
        elif c == "#" or (text.startswith("--", i) and (i + 2 >= n or text[i + 2] in " \t\r\n")):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif text.startswith(delim, i):
            flush(start, i)
            i += len(delim)
            start = i
        else:
            i += 1
    flush(start, n)
    return out


def statement_at(text: str, offset: int) -> str | None:
    """The statement containing (or just before) the cursor offset."""
    stmts = split_sql(text)
    best = None
    for a, b, s in stmts:
        if a <= offset <= b + 1:
            return s
        if b < offset:
            best = s
    return best


def statement_span(text: str, offset: int) -> tuple[int, int] | None:
    """(start, end) character offsets of the statement at the cursor, its ';' included."""
    pick = None
    for a, b, st in split_sql(text):
        if a <= offset <= b + 1 or b < offset:
            start = a + (len(text[a:b]) - len(text[a:b].lstrip()))
            end = start + len(text[start:b].rstrip())
            if b < len(text) and text[b] == ";":
                end = b + 1
            pick = (start, end)
            if a <= offset <= b + 1:
                return pick
    return pick


# :name parameters. Strings, quoted names and comments are skipped; so are PostgreSQL's ::casts,
# MySQL's := and a:b with a word right before the colon.
_PARAM_SCAN = re.compile(r"'(?:[^'\\]|\\.|'')*'|\"(?:[^\"\\]|\\.)*\"|`[^`]*`|--[^\n]*|#[^\n]*|/\*.*?\*/"
                         r"|(?<![:\w]):([A-Za-z_]\w*)", re.S)


def param_names(sql: str) -> list[str]:
    """The :name parameters in the SQL, in order, each once."""
    seen: list[str] = []
    for m in _PARAM_SCAN.finditer(sql):
        if m.group(1) and m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def param_literal(raw: str, mysql: bool = True) -> str:
    """What a typed value becomes in SQL: numbers and NULL as they are, 'quoted' text kept, else quoted."""
    v = raw.strip()
    if re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", v) or v.upper() in ("NULL", "TRUE", "FALSE"):
        return v
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v
    v = raw.replace("\\", "\\\\") if mysql else raw
    return "'" + v.replace("'", "''") + "'"


def fill_params(sql: str, values: dict[str, str], mysql: bool = True) -> str:
    def sub(m: re.Match) -> str:
        name = m.group(1)
        return param_literal(values[name], mysql) if name and name in values else m.group(0)
    return _PARAM_SCAN.sub(sub, sql)


class ParamScreen(ModalScreen[dict | None]):
    """Asks for the value of each :name parameter before a run; remembers the last values."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, names: list[str], last: dict[str, str]) -> None:
        super().__init__()
        self.names, self.last = names, last

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog", id="pm-dialog"):
            yield Static(Text("Values for this query", style="bold"))
            yield Static(Text("Numbers and NULL go in as they are; anything else becomes a quoted text value.",
                              style=design.MUTED))
            for n in self.names:
                yield Label(f":{n}")
                yield Input(value=self.last.get(n, ""), id=f"pm-{n}")
            with Horizontal(classes="buttons"):
                yield Button("Run", variant="primary", id="pm-run")
                yield Button("Cancel", id="pm-cancel")

    def on_mount(self) -> None:
        self.query_one(f"#pm-{self.names[0]}", Input).focus()

    def values(self) -> dict[str, str]:
        return {n: self.query_one(f"#pm-{n}", Input).value for n in self.names}

    @on(Input.Submitted)
    def _next(self, event: Input.Submitted) -> None:
        ids = [f"pm-{n}" for n in self.names]
        i = ids.index(event.input.id)
        if i + 1 < len(ids):
            self.query_one(f"#{ids[i + 1]}", Input).focus()
        else:
            self.dismiss(self.values())

    @on(Button.Pressed, "#pm-run")
    def _run(self) -> None:
        self.dismiss(self.values())

    @on(Button.Pressed, "#pm-cancel")
    def _cancel(self) -> None:
        self.dismiss(None)


def first_line(stmt: str, width: int = 100) -> str:
    s = " ".join(strip_leading_comments(stmt).split())
    return s if len(s) <= width else s[: width - 1] + "…"


# =====================================================================
#  Formatting
# =====================================================================

def format_sql(text: str) -> str:
    import sqlparse
    return sqlparse.format(text, reindent=True, keyword_case="upper", indent_width=4,
                           use_space_around_operators=True).strip() + "\n"


# =====================================================================
#  Autocomplete
# =====================================================================

KEYWORDS = sorted(set("""
SELECT FROM WHERE AND OR NOT IN IS NULL LIKE BETWEEN EXISTS AS ON USING JOIN INNER LEFT RIGHT
CROSS NATURAL OUTER FULL UNION ALL DISTINCT GROUP BY HAVING ORDER ASC DESC LIMIT OFFSET
INSERT INTO VALUES UPDATE SET DELETE REPLACE CREATE TABLE DATABASE SCHEMA VIEW INDEX UNIQUE
PRIMARY KEY FOREIGN REFERENCES CONSTRAINT DEFAULT AUTO_INCREMENT CHECK ALTER ADD DROP
COLUMN MODIFY CHANGE RENAME TO TRUNCATE IF CASE WHEN THEN ELSE END WITH RECURSIVE
PROCEDURE FUNCTION TRIGGER EVENT BEGIN DECLARE RETURN RETURNS CALL BEFORE AFTER EACH ROW
FOR SHOW DESCRIBE EXPLAIN ANALYZE USE GRANT REVOKE COMMIT ROLLBACK START TRANSACTION
OVER PARTITION WINDOW ROWS RANGE UNBOUNDED PRECEDING FOLLOWING CURRENT
INT INTEGER BIGINT SMALLINT TINYINT DECIMAL FLOAT DOUBLE VARCHAR CHAR TEXT LONGTEXT DATE
DATETIME TIMESTAMP TIME YEAR BOOLEAN JSON BLOB ENUM UNSIGNED TRUE FALSE
COUNT SUM AVG MIN MAX CONCAT CONCAT_WS SUBSTRING LENGTH CHAR_LENGTH UPPER LOWER TRIM ROUND
FLOOR CEIL ABS MOD NOW CURDATE CURTIME DATE_FORMAT DATEDIFF DATE_ADD DATE_SUB YEAR MONTH DAY
COALESCE IFNULL NULLIF CAST CONVERT GROUP_CONCAT ROW_NUMBER RANK DENSE_RANK LAG LEAD
FIRST_VALUE LAST_VALUE NTILE JSON_EXTRACT JSON_OBJECT JSON_ARRAY REPLACE LPAD RPAD
""".split()))
FUNCTIONS = set("""COUNT SUM AVG MIN MAX CONCAT CONCAT_WS SUBSTRING LENGTH CHAR_LENGTH UPPER LOWER TRIM
ROUND FLOOR CEIL ABS MOD NOW CURDATE CURTIME DATE_FORMAT DATEDIFF DATE_ADD DATE_SUB COALESCE IFNULL
NULLIF CAST CONVERT GROUP_CONCAT ROW_NUMBER RANK DENSE_RANK LAG LEAD FIRST_VALUE LAST_VALUE NTILE
JSON_EXTRACT JSON_OBJECT JSON_ARRAY LPAD RPAD""".split())

_ALIAS_RE = re.compile(r"\b(?:FROM|JOIN|UPDATE|INTO)\s+`?(\w+)`?(?:\.`?(\w+)`?)?(?:\s+(?:AS\s+)?`?(\w+)`?)?", re.I)
_NOT_ALIAS = {"where", "on", "using", "join", "left", "right", "inner", "cross", "group", "order",
              "limit", "set", "values", "natural", "having", "union", "select", "as", "straight_join"}


class Schema:
    """Names known for completion: databases, tables and columns of the database in use."""

    def __init__(self) -> None:
        self.databases: list[str] = []
        self.tables: dict[str, list[str]] = {}   # table -> columns

    def load(self, db_module, current_db: str) -> None:
        import engines
        if not engines.is_mysql(db_module.ACTIVE):
            try:
                with engines.open_conn(db_module.ACTIVE, db_module.password(), current_db or None) as c:
                    self.databases = engines.databases(c)
                    self.tables = {}
                    for schema, tabs in engines.catalog(c).items():
                        for t, info in tabs.items():
                            self.tables[t] = [col for col, _, _ in info["columns"]]
            except Exception:
                pass
            return
        try:
            self.databases = db_module.databases()
            self.tables = {}
            if current_db:
                _, rows = db_module.query(
                    "SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME, ORDINAL_POSITION", (current_db,))
                for t, c in rows:
                    self.tables.setdefault(t, []).append(c)
        except Exception:
            pass


def word_before(line: str, col: int) -> str:
    m = re.search(r"[\w.`]*$", line[:col])
    return m.group(0).replace("`", "") if m else ""


def suggestions(schema: Schema, text: str, word: str, limit: int = 12) -> list[tuple[str, str]]:
    """[(text to insert, kind)] for the word being typed."""
    if "." in word:
        owner, _, part = word.rpartition(".")
        owner_l = owner.lower()
        aliases = {}
        for m in _ALIAS_RE.finditer(text):
            table = m.group(2) or m.group(1)
            alias = m.group(3)
            if alias and alias.lower() not in _NOT_ALIAS:
                aliases[alias.lower()] = table
        table = next((t for t in schema.tables if t.lower() == owner_l), None) or aliases.get(owner_l)
        cols = schema.tables.get(table or "", [])
        if not cols:
            for t in schema.tables:
                if t.lower() == (table or "").lower():
                    cols = schema.tables[t]
        return [(c, "column") for c in cols if c.lower().startswith(part.lower())][:limit]
    w = word.lower()
    if not w:
        return []
    out: list[tuple[str, str]] = []
    seen = set()

    def add(name: str, kind: str) -> None:
        if name.lower().startswith(w) and name.lower() not in seen and name.lower() != w:
            seen.add(name.lower())
            out.append((name, kind))

    for t in schema.tables:
        add(t, "table")
    for t, cols in schema.tables.items():
        for c in cols:
            add(c, f"column · {t}")
    for d in schema.databases:
        add(d, "database")
    for k in KEYWORDS:
        add(k, "function" if k in FUNCTIONS else "keyword")
    return out[:limit]


class Completer(OptionList):
    """Pop-up list shown under the cursor while typing."""

    DEFAULT_CSS = """
    Completer { position: absolute; overlay: screen; width: 44; height: auto; max-height: 10;
                background: $panel; border: round $primary; display: none; padding: 0; }
    """
    can_focus = False

    def show_items(self, items: list[tuple[str, str]], x: int, y: int) -> None:
        self.clear_options()
        for name, kind in items:
            self.add_option(Option(Text.assemble((name, "bold"), "  ", (kind, "dim")), id=name))
        self.highlighted = 0
        self.styles.offset = (x, y)
        self.display = True

    @property
    def choice(self) -> str | None:
        if self.highlighted is None or not self.option_count:
            return None
        return self.get_option_at_index(self.highlighted).id


# =====================================================================
#  Result grids
# =====================================================================

def cell(v):
    if v is None:
        return Text("NULL", style="dim italic")
    if isinstance(v, (bytes, bytearray)):
        return Text(f"<{len(v)} bytes>", style="dim")
    s = str(v)
    return s if len(s) <= 80 else s[:79] + "…"


def edit_target(fields, primary_key) -> tuple[dict | None, str]:
    """Can this result be edited in the grid? Returns (info, reason-if-not).

    Only when every real column comes from ONE table (same alias) and its whole primary key is in
    the result, so each grid row maps to exactly one table row."""
    srcs = {((f.db or b"").decode() if isinstance(f.db, bytes) else f.db, f.org_table, f.table_name)
            for f in fields if f.org_table}
    if not srcs:
        return None, "read-only: no table columns in this result"
    if len(srcs) > 1:
        return None, "read-only: columns come from more than one table (JOIN)"
    dbname, table, alias = srcs.pop()
    try:
        pk = primary_key(dbname, table)
    except Exception:
        pk = []
    if not pk:
        return None, f"read-only: {table} has no primary key (or is a view)"
    cols = [f.org_name if f.org_table == table and f.table_name == alias else None for f in fields]
    missing = [k for k in pk if k not in cols]
    if missing:
        return None, f"read-only: add {', '.join(missing)} to the SELECT to edit {table}"
    return dict(db=dbname, table=table, cols=cols, pk={k: cols.index(k) for k in pk}), ""


# =====================================================================
#  History and snippets
# =====================================================================

def add_history(conn: str, db: str, sql: str, ok: bool, ms: float, rows: int | None,
                examined: int | None = None) -> None:
    rec = dict(t=time.strftime("%Y-%m-%d %H:%M:%S"), conn=conn, db=db, sql=sql, ok=ok,
               ms=round(ms, 1), rows=rows)
    if examined is not None:
        rec["examined"] = examined
    with open(HISTORY, "a") as f:
        f.write(json.dumps(rec) + "\n")


def load_history(limit: int = 2000) -> list[dict]:
    if not HISTORY.exists():
        return []
    lines = HISTORY.read_text().splitlines()
    if len(lines) > 5000:  # keep the file small
        HISTORY.write_text("\n".join(lines[-5000:]) + "\n")
    out = []
    for ln in reversed(lines[-limit:]):
        try:
            out.append(json.loads(ln))
        except ValueError:
            pass
    return out


def clear_history() -> None:
    HISTORY.unlink(missing_ok=True)


BUILTIN_SNIPPETS = [
    ("Select all rows", "SELECT *\nFROM table_name\nLIMIT 100;"),
    ("Filter and sort", "SELECT col1, col2\nFROM table_name\nWHERE col1 = 'value'\nORDER BY col2 DESC;"),
    ("Count per group", "SELECT col, COUNT(*) AS how_many\nFROM table_name\nGROUP BY col\nHAVING COUNT(*) > 1\nORDER BY how_many DESC;"),
    ("Inner join", "SELECT a.*, b.*\nFROM table_a AS a\nJOIN table_b AS b ON b.a_id = a.id;"),
    ("Left join (keep all left rows)", "SELECT a.*, b.*\nFROM table_a AS a\nLEFT JOIN table_b AS b ON b.a_id = a.id\nWHERE b.id IS NULL;  -- rows with no match"),
    ("Subquery", "SELECT *\nFROM table_name\nWHERE col IN (SELECT col FROM other_table WHERE cond);"),
    ("CTE (WITH)", "WITH totals AS (\n    SELECT customer_id, SUM(amount) AS total\n    FROM orders\n    GROUP BY customer_id\n)\nSELECT *\nFROM totals\nWHERE total > 1000;"),
    ("Window: rank within group", "SELECT *,\n       RANK() OVER (PARTITION BY dept ORDER BY salary DESC) AS rnk\nFROM employees;"),
    ("Running total", "SELECT day, amount,\n       SUM(amount) OVER (ORDER BY day) AS running_total\nFROM sales;"),
    ("Create table", "CREATE TABLE table_name (\n    id INT AUTO_INCREMENT PRIMARY KEY,\n    name VARCHAR(100) NOT NULL,\n    created_at DATETIME DEFAULT CURRENT_TIMESTAMP\n);"),
    ("Insert rows", "INSERT INTO table_name (col1, col2) VALUES\n    ('a', 1),\n    ('b', 2);"),
    ("Update safely", "START TRANSACTION;\nUPDATE table_name SET col = 'new' WHERE id = 1;\nSELECT * FROM table_name WHERE id = 1;  -- check it\nCOMMIT;  -- or ROLLBACK;"),
    ("Delete safely", "START TRANSACTION;\nDELETE FROM table_name WHERE id = 1;\nCOMMIT;  -- or ROLLBACK;"),
    ("Add a foreign key", "ALTER TABLE child\n    ADD CONSTRAINT fk_child_parent\n    FOREIGN KEY (parent_id) REFERENCES parent(id);"),
    ("Create view", "CREATE OR REPLACE VIEW view_name AS\nSELECT col1, col2\nFROM table_name\nWHERE cond;"),
    ("Stored procedure", "DELIMITER //\nCREATE PROCEDURE proc_name(IN p_id INT)\nBEGIN\n    SELECT * FROM table_name WHERE id = p_id;\nEND //\nDELIMITER ;\n\nCALL proc_name(1);"),
    ("Find duplicates", "SELECT col, COUNT(*)\nFROM table_name\nGROUP BY col\nHAVING COUNT(*) > 1;"),
    ("Nth highest value", "SELECT DISTINCT salary\nFROM employees\nORDER BY salary DESC\nLIMIT 1 OFFSET 1;  -- 2nd highest"),
]


def load_snippets() -> list[dict]:
    mine = []
    if SNIPPETS.exists():
        try:
            mine = json.loads(SNIPPETS.read_text())
        except ValueError:
            mine = []
    return [dict(name=n, sql=s, mine=False) for n, s in BUILTIN_SNIPPETS] + \
           [dict(name=m["name"], sql=m["sql"], mine=True) for m in mine]


def save_snippet(name: str, sql: str) -> None:
    mine = [s for s in load_snippets() if s["mine"] and s["name"] != name]
    mine.append(dict(name=name, sql=sql, mine=True))
    SNIPPETS.write_text(json.dumps([dict(name=s["name"], sql=s["sql"]) for s in mine], indent=2))


def delete_snippet(name: str) -> None:
    mine = [s for s in load_snippets() if s["mine"] and s["name"] != name]
    SNIPPETS.write_text(json.dumps([dict(name=s["name"], sql=s["sql"]) for s in mine], indent=2))


# =====================================================================
#  EXPLAIN
# =====================================================================

EXPLAINABLE = re.compile(r"(SELECT|WITH|UPDATE|DELETE|INSERT|REPLACE|TABLE)\b", re.I)

ACCESS = {
    "ALL": ("red", "reads EVERY row (full table scan) — slow on big tables"),
    "index": ("yellow", "reads the whole index from start to end"),
    "range": ("green", "uses an index to read only a range of rows"),
    "ref": ("green", "uses an index to find the matching rows"),
    "eq_ref": ("green", "one row per join step via a unique index (best for joins)"),
    "const": ("green", "at most one row, found by primary key/unique index"),
    "system": ("green", "table has one row"),
    "fulltext": ("green", "uses a FULLTEXT index"),
    "index_merge": ("yellow", "combines several indexes"),
}


def explain_notes(headers: list[str], rows: list[tuple]) -> list[Text]:
    notes: list[Text] = []
    for r in rows:
        d = dict(zip(headers, r))
        table, typ, extra = d.get("table") or "?", d.get("type") or "", d.get("Extra") or ""
        style, what = ACCESS.get(typ, ("white", typ or "no table access"))
        line = Text.assemble((f"• {table}: ", "bold"), (what, style),
                             f"  (key: {d.get('key') or 'none'}, ~{d.get('rows') or 0} rows examined)")
        notes.append(line)
        if typ == "ALL":
            notes.append(Text("    tip: add an index on the column(s) used in WHERE / JOIN ... ON for this table",
                              style="yellow"))
        if "Using filesort" in extra:
            notes.append(Text("    tip: sorting rows separately (filesort); an index matching ORDER BY avoids it",
                              style="yellow"))
        if "Using temporary" in extra:
            notes.append(Text("    note: builds a temporary table (GROUP BY / DISTINCT / UNION)", style="yellow"))
        if "Using index" in extra and "condition" not in extra:
            notes.append(Text("    good: answered from the index alone (covering index)", style="green"))
    return notes


def colour_tree(plan: str) -> Text:
    out = Text()
    for ln in plan.splitlines():
        style = ""
        if "Table scan" in ln:
            style = "red"
        elif "index lookup" in ln.lower() or "Index range scan" in ln or "Covering index" in ln:
            style = "green"
        elif "Filter" in ln or "Sort" in ln or "Aggregate" in ln or "temporary" in ln:
            style = "yellow"
        out.append(ln + "\n", style=style)
    return out


class ExplainPane(TabPane):
    def __init__(self, stmt: str, headers, rows, tree: str, analyze: str | None, vjson: str | None = None,
                 vreal: bool = False) -> None:
        super().__init__("Explain", id="explain-pane")
        self.stmt, self.headers, self.rows, self.plan_tree, self.analyze = stmt, headers, rows, tree, analyze
        self.vjson, self.vreal = vjson, vreal

    def compose(self) -> ComposeResult:
        from textual.containers import VerticalScroll
        with Horizontal(classes="toolbar"):
            yield Static(f" Plan for: {first_line(self.stmt, 80)}  ", classes="pageinfo")
            if self.analyze is None and re.match(r"(SELECT|WITH|TABLE)\b", strip_leading_comments(self.stmt), re.I):
                yield Button("EXPLAIN ANALYZE (runs it, real times)", id="x-analyze", compact=True)
        with VerticalScroll():
            if self.vjson:
                import visual_explain
                yield Static(Text("◇ Visual Explain" + (" Analyze (real numbers)" if self.vreal else ""),
                                  style="bold"))
                yield Static(visual_explain.render(self.vjson, self.vreal), classes="vexplain")
                yield Static("")
            yield Static(Text("How MySQL will read each table:", style="bold"))
            for n in explain_notes(self.headers, self.rows):
                yield Static(n)
            yield Static(Text("\nPlan tree (read from the most indented line up):", style="bold"))
            yield Static(colour_tree(self.plan_tree))
            if self.analyze:
                yield Static(Text("EXPLAIN ANALYZE (actual time=first row..all rows ms, rows, loops):", style="bold"))
                yield Static(colour_tree(self.analyze))
            yield Static(Text("\nEXPLAIN table:", style="bold"))
            yield DataTable(zebra_stripes=True, classes="xgrid")

    def on_mount(self) -> None:
        g = self.query_one(DataTable)
        g.add_columns(*self.headers)
        g.add_rows([[cell(v) for v in r] for r in self.rows])

    @on(Button.Pressed, "#x-analyze")
    def run_analyze(self) -> None:
        self.app.action_explain(analyze=True, stmt=self.stmt)


# =====================================================================
#  History & snippets window
# =====================================================================

from textual.binding import Binding  # noqa: E402
from textual.containers import Vertical  # noqa: E402
from textual.screen import ModalScreen  # noqa: E402
from textual.widgets import Input, TabbedContent  # noqa: E402


class HistoryScreen(ModalScreen[dict | None]):
    """Returns {"action": "insert"|"run", "sql": ...}."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Close")]

    def __init__(self, selection: str) -> None:
        super().__init__()
        self.selection = selection
        self.hist = load_history()
        self.snips = load_snippets()
        self.hist_shown: list[dict] = []

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog designer"):
            yield Static("[b]History & snippets[/b]   [dim]Enter = put into the editor · Esc closes[/dim]")
            with TabbedContent(id="h-tabs"):
                with TabPane("🕘 History", id="h-hist"):
                    yield Input(placeholder="search past queries…", id="h-search")
                    yield OptionList(id="h-list")
                    yield Static(id="h-preview", classes="hpreview")
                    with Horizontal(classes="buttons left"):
                        yield Button("Put in editor", id="h-insert", variant="primary", compact=True)
                        yield Button("▶ Run again", id="h-run", compact=True)
                        yield Button("★ Save as snippet", id="h-tosnip", compact=True)
                        yield Button("Clear history", id="h-clear", compact=True, variant="error")
                with TabPane("★ Snippets", id="h-snip"):
                    yield OptionList(id="s-list")
                    yield Static(id="s-preview", classes="hpreview")
                    with Horizontal(classes="buttons left"):
                        yield Button("Put in editor", id="s-insert", variant="primary", compact=True)
                        yield Button("✕ Delete (yours only)", id="s-del", compact=True, variant="error")
                    yield Label("Save the editor's selected text as a snippet:")
                    with Horizontal(classes="row"):
                        yield Input(placeholder="snippet name", id="s-name")
                        yield Button("★ Save selection", id="s-save", compact=True)

    def on_mount(self) -> None:
        self.fill_hist("")
        self.fill_snips()
        self.query_one("#h-search", Input).focus()

    # ----- history -----
    def fill_hist(self, needle: str) -> None:
        ol = self.query_one("#h-list", OptionList)
        ol.clear_options()
        n = needle.lower()
        self.hist_shown = [h for h in self.hist if n in h["sql"].lower()][:500]
        for i, h in enumerate(self.hist_shown):
            mark = ("✓ ", "green") if h["ok"] else ("✗ ", "red")
            ol.add_option(Option(Text.assemble(mark, (h["t"][5:16] + " ", "dim"), (f"{h['db'] or '-'} ", "cyan"),
                                               first_line(h["sql"], 90)), id=str(i)))
        if self.hist_shown:
            ol.highlighted = 0
        else:
            self.query_one("#h-preview", Static).update("[dim]Nothing yet — every statement you run lands here.[/dim]")

    @on(Input.Changed, "#h-search")
    def searched(self, event: Input.Changed) -> None:
        self.fill_hist(event.value)

    @on(Input.Submitted, "#h-search")
    def search_enter(self) -> None:
        self.query_one("#h-list", OptionList).focus()

    def hist_pick(self) -> dict | None:
        ol = self.query_one("#h-list", OptionList)
        return self.hist_shown[ol.highlighted] if ol.highlighted is not None and self.hist_shown else None

    @on(OptionList.OptionHighlighted, "#h-list")
    def hist_hi(self) -> None:
        h = self.hist_pick()
        if h:
            rows = "" if h["rows"] is None else f" · {h['rows']} row(s)"
            self.query_one("#h-preview", Static).update(Text.assemble(
                (f"{h['t']} · {h['conn']} · {h['db'] or '-'} · {h['ms']} ms{rows}\n", "dim"), h["sql"]))

    @on(OptionList.OptionSelected, "#h-list")
    @on(Button.Pressed, "#h-insert")
    def hist_insert(self) -> None:
        h = self.hist_pick()
        if h:
            self.dismiss({"action": "insert", "sql": h["sql"].rstrip(";") + ";"})

    @on(Button.Pressed, "#h-run")
    def hist_run(self) -> None:
        h = self.hist_pick()
        if h:
            self.dismiss({"action": "run", "sql": h["sql"]})

    @on(Button.Pressed, "#h-tosnip")
    def hist_to_snip(self) -> None:
        h = self.hist_pick()
        if h:
            name = first_line(h["sql"], 40)
            save_snippet(name, h["sql"])
            self.snips = load_snippets()
            self.fill_snips()
            self.app.notify(f"Saved snippet “{name}”")

    @on(Button.Pressed, "#h-clear")
    def hist_clear(self) -> None:
        clear_history()
        self.hist = []
        self.fill_hist("")

    # ----- snippets -----
    def fill_snips(self) -> None:
        ol = self.query_one("#s-list", OptionList)
        ol.clear_options()
        for i, sn in enumerate(self.snips):
            ol.add_option(Option(Text.assemble(("★ " if sn["mine"] else "  ", "yellow"), sn["name"]), id=str(i)))
        ol.highlighted = 0

    def snip_pick(self) -> dict | None:
        ol = self.query_one("#s-list", OptionList)
        return self.snips[ol.highlighted] if ol.highlighted is not None and self.snips else None

    @on(OptionList.OptionHighlighted, "#s-list")
    def snip_hi(self) -> None:
        sn = self.snip_pick()
        if sn:
            self.query_one("#s-preview", Static).update(sn["sql"])

    @on(OptionList.OptionSelected, "#s-list")
    @on(Button.Pressed, "#s-insert")
    def snip_insert(self) -> None:
        sn = self.snip_pick()
        if sn:
            self.dismiss({"action": "insert", "sql": sn["sql"]})

    @on(Button.Pressed, "#s-del")
    def snip_del(self) -> None:
        sn = self.snip_pick()
        if sn and sn["mine"]:
            delete_snippet(sn["name"])
            self.snips = load_snippets()
            self.fill_snips()

    @on(Button.Pressed, "#s-save")
    def snip_save(self) -> None:
        name = self.query_one("#s-name", Input).value.strip()
        if not self.selection.strip():
            self.app.notify("Select some SQL in the editor first, then open ⌥H", severity="warning")
            return
        if not name:
            self.app.notify("Give the snippet a name", severity="warning")
            return
        save_snippet(name, self.selection.strip())
        self.snips = load_snippets()
        self.fill_snips()
        self.app.notify(f"Saved snippet “{name}”")


class PickScreen(ModalScreen[str | None]):
    """Pick one item from a list; returns its key."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, title: str, items: list[tuple[str, str]]) -> None:
        super().__init__()
        from paths import keys
        self.t, self.items = keys(title), [(k, keys(v)) for k, v in items]

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(Text(self.t, style="bold"))
            opts = []
            for key, label in self.items:
                if key.startswith("§"):
                    opts.append(Option(Text(label.upper(), style=f"bold {design.MUTED}"), id=key, disabled=True))
                else:
                    opts.append(Option(label, id=key))
            yield OptionList(*opts, id="pick-list")
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="pick-cancel")

    @on(OptionList.OptionSelected, "#pick-list")
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    @on(Button.Pressed, "#pick-cancel")
    def cancel(self) -> None:
        self.dismiss(None)


from results import ResultPane, stats_line, text_table  # noqa: E402,F401  (kept here for old imports)
