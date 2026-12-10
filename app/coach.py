"""The SQL coach: explains a failed statement in plain English and says what to look at next.

It teaches — it never writes the corrected statement for you. Each hint names the problem, points at
where it is, and gives the next step in words (which keyword or idea to look up, which name is close)."""

from __future__ import annotations

import difflib
import re

KEYWORDS = ("SELECT", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "USE", "SHOW", "DESCRIBE",
            "DESC", "EXPLAIN", "TRUNCATE", "RENAME", "REPLACE", "GRANT", "REVOKE", "SET", "BEGIN", "START",
            "COMMIT", "ROLLBACK", "CALL", "WITH", "LOCK", "UNLOCK", "ANALYZE", "OPTIMIZE", "SAVEPOINT",
            "RELEASE", "HANDLER", "LOAD", "DO", "PREPARE", "EXECUTE", "DEALLOCATE", "FLUSH", "KILL", "TABLE",
            "VALUES", "CHECK", "REPAIR", "CHECKSUM", "INSTALL", "UNINSTALL", "XA", "IMPORT", "HELP", "SIGNAL")

WRONG_VERBS = {
    "REMOVE": "MySQL has no REMOVE command. Removing a whole table (or database) is done with the DROP keyword; "
              "removing rows from a table is done with DELETE … FROM.",
    "ERASE": "MySQL has no ERASE command. Look at DROP (remove a whole table) and DELETE … FROM (remove rows).",
    "MAKE": "MySQL has no MAKE command. New tables and databases are made with CREATE.",
    "ADD": "A statement can't start with ADD. Adding rows uses INSERT INTO; adding a column is part of ALTER TABLE.",
    "CHANGE": "A statement can't start with CHANGE. Changing rows uses UPDATE; changing a table's design uses "
              "ALTER TABLE.",
    "MODIFY": "A statement can't start with MODIFY. Changing rows uses UPDATE; changing a column uses ALTER TABLE.",
    "EDIT": "MySQL has no EDIT command. Changing rows is done with UPDATE … SET.",
    "GET": "MySQL has no GET command. Reading rows is done with SELECT … FROM.",
    "FIND": "MySQL has no FIND command. Reading rows is done with SELECT, and filtering with WHERE.",
    "SHOWS": "Did you mean SHOW (no S)?",
    "SELCT": "Typo: the keyword is SELECT.", "SLECT": "Typo: the keyword is SELECT.",
    "SELET": "Typo: the keyword is SELECT.", "INSRT": "Typo: the keyword is INSERT.",
    "CRATE": "Typo: the keyword is CREATE.", "CREAT": "Typo: the keyword is CREATE.",
    "UPADTE": "Typo: the keyword is UPDATE.", "DELTE": "Typo: the keyword is DELETE.",
}


def _first_word(stmt: str) -> str:
    s = re.sub(r"(--[^\n]*|#[^\n]*|/\*.*?\*/)", " ", stmt, flags=re.S).strip()
    m = re.match(r"[A-Za-z_]+", s)
    return m.group(0).upper() if m else ""


def _clean(stmt: str) -> str:
    return re.sub(r"(--[^\n]*|#[^\n]*|/\*.*?\*/)", " ", stmt, flags=re.S).strip()


def _close(name: str, options) -> list[str]:
    opts = list(options)
    lower = {o.lower(): o for o in opts}
    hits = difflib.get_close_matches(name.lower(), list(lower), n=3, cutoff=0.6)
    return [lower[h] for h in hits]


def _quote_names(names) -> str:
    names = list(names)
    return ", ".join(f"'{n}'" for n in names[:8]) + (" …" if len(names) > 8 else "")


def _near(msg: str) -> str:
    m = re.search(r"near '(.*?)' at line (\d+)", msg, re.S)
    if not m:
        return ""
    bit = m.group(1).strip().splitlines()[0][:60] if m.group(1).strip() else ""
    return f"MySQL got confused right before “{bit}”." if bit else "MySQL got confused at the very end of the statement."


def _syntax(stmt: str, msg: str) -> list[str]:
    s = _clean(stmt)
    up = s.upper()
    word = _first_word(s)
    out: list[str] = []
    if word and word not in KEYWORDS:
        if word in WRONG_VERBS:
            return [WRONG_VERBS[word]]
        starts = [k for k in KEYWORDS if k.startswith(word) and len(word) >= 2]
        close = starts or _close(word, KEYWORDS)
        rest = re.sub(r"^\s*[A-Za-z_]+", "", s, count=1).lstrip()
        if close and re.match(rf"{close[0]}\b", rest, re.I):
            return [f"There's a stray ‘{word}’ in front of {close[0]} — it looks like leftover typing. Delete it "
                    f"so the statement starts with {close[0]}."]
        if close:
            return [f"‘{word}’ isn't a SQL command. Did you mean {close[0]}?"]
        return [f"‘{word}’ isn't a SQL command. A statement starts with a verb such as SELECT, INSERT, UPDATE, "
                f"DELETE, CREATE or DROP."]
    if re.match(r"DELETE\s+TABLE\b", up):
        return ["DELETE removes rows, and its form is DELETE FROM table …. To remove the whole table itself, "
                "the keyword is DROP."]
    if re.match(r"USE\s+TABLE\b", up):
        return ["USE switches the database, not a table (USE database_name). Tables are named inside "
                "SELECT/INSERT/UPDATE statements."]
    if word == "INSERT":
        if not re.match(r"INSERT\s+(IGNORE\s+)?INTO\b", up):
            out.append("An INSERT is written INSERT INTO table (columns) VALUES (…). The word INTO comes "
                       "straight after INSERT, then the table name.")
        elif "VALUES" not in up and "SELECT" not in up and " SET " not in f" {up} ":
            out.append("This INSERT has no VALUES part. After the column list, the keyword VALUES introduces "
                       "the row(s) to add, each in its own brackets.")
        elif re.search(r"INTO\s+\w+\s*\(\s*[\d'\"]", s, re.I):
            out.append("The brackets right after the table name are for column NAMES. The values go in a second "
                       "pair of brackets after the word VALUES.")
    if word == "UPDATE" and " SET " not in f" {up} ":
        out.append("An UPDATE needs SET: UPDATE table SET column = value … (and usually a WHERE).")
    if word == "SELECT" and re.search(r",\s*FROM\b", up):
        out.append("There's a comma right before FROM. The last column in the list has no comma after it.")
    if word == "CREATE" and re.search(r",\s*\)\s*;?\s*$", s):
        out.append("There's a comma right before the closing bracket. The last column definition has no comma "
                   "after it.")
    if s.count("(") != s.count(")"):
        out.append(f"The brackets don't match: {s.count('(')} opening ‘(’ but {s.count(')')} closing ‘)’.")
    if (s.count("'") - s.count("\\'")) % 2:
        out.append("A text value isn't closed: there's an odd number of ' quotes.")
    if s.count('"') % 2:
        out.append('A text value isn\'t closed: there\'s an odd number of " quotes.')
    if re.search(r"\bWHERE\b[^;]*\b(SUM|COUNT|AVG|MIN|MAX)\s*\(", up):
        out.append("Totals like COUNT/SUM can't be filtered in WHERE (WHERE looks at single rows). Filters on "
                   "group totals belong in HAVING, after GROUP BY.")
    m = re.search(r"near '(\w+)", msg)
    word_near = m.group(1) if m else ""
    if not out and word_near.upper() in ("ORDER", "GROUP", "LIMIT", "HAVING", "WHERE", "FROM"):
        out.append("Check the order of the clauses. It is always: SELECT … FROM … WHERE … GROUP BY … HAVING … "
                   "ORDER BY … LIMIT ….")
    reserved = ("order", "group", "key", "table", "select", "index", "desc", "user", "rank", "range",
                "condition", "check", "values", "column", "from", "where", "limit", "interval", "status")
    if word_near.lower() in reserved and re.search(
            rf"(\b(TABLE|INTO|FROM|JOIN|UPDATE)\s+{word_near}\b|[(,]\s*{word_near}\s+(INT|VARCHAR|TEXT|CHAR|DATE|"
            rf"DECIMAL|BOOL|FLOAT|DOUBLE|BIGINT|TINYINT|TIMESTAMP|DATETIME|ENUM)\b)", s, re.I):
        out = [f"‘{word_near}’ is a reserved SQL word, so it can't be used as a plain table/column name. Wrap it "
               f"in backticks (`{word_near}`), or better, pick another name."]
    if not out:
        near = _near(msg)
        out.append((near + " " if near else "") + "Read the statement from that spot backwards: a missing comma, "
                   "a missing keyword or a misspelled word just before it is the usual cause.")
    return out


def explain(code: int | None, msg: str, stmt: str, schema=None, current_db: str = "") -> list[str]:
    """Hint lines (plain English, no finished SQL) for one MySQL error."""
    tables = dict(getattr(schema, "tables", {}) or {})
    dbs = list(getattr(schema, "databases", []) or [])
    cols = sorted({c for cs in tables.values() for c in cs})
    s = _clean(stmt)
    up = s.upper()
    q = re.findall(r"'([^']*)'", msg)

    if code == 1064:
        return _syntax(stmt, msg)
    if code == 1050:
        return [f"The table {q[0] if q else ''} already exists, so it can't be created again. This often happens "
                f"when you press ⌥R (Run all) a second time: the whole file runs again, CREATE included.",
                "Next: run just the statement you're on with ⌥↵, or use ▶ Run new (skips statements that already "
                "worked). To make the CREATE safe to repeat, look up “IF NOT EXISTS”."]
    if code == 1007:
        return ["That database already exists. Running the file again re-runs the CREATE DATABASE.",
                "Next: use ⌥↵ (only this statement) or ▶ Run new, or look up “IF NOT EXISTS”."]
    if code == 1049:
        close = _close(q[0], dbs) if q else []
        return [f"There's no database called {q[0] if q else 'that'}." +
                (f" Did you mean {_quote_names(close)}?" if close else ""),
                f"Databases on this server: {_quote_names(dbs)}." if dbs else "Use SHOW DATABASES to list them."]
    if code == 1046:
        return ["No database is selected, so MySQL doesn't know where your table lives.",
                "Next: pick one with ⌥D (or a USE statement), or write the name as database.table."]
    if code == 1146:
        name = (q[0].split(".")[-1]) if q else ""
        close = _close(name, tables) if name else []
        lines = [f"The table ‘{name}’ doesn't exist in {current_db or 'this database'}."]
        if close:
            lines.append(f"Did you mean {_quote_names(close)}? (Table names must match exactly.)")
        elif tables:
            lines.append(f"Tables here: {_quote_names(sorted(tables))}.")
        else:
            lines.append("This database has no tables yet — create one first, or switch database with ⌥D.")
        return lines
    if code == 1054:
        name = q[0].split(".")[-1] if q else ""
        if word_is_unquoted_value(name, s):
            return [f"‘{name}’ is being read as a column name, but it looks like a text value.",
                    "Text values must be in quotes ('like this'); numbers don't need quotes."]
        where = q[1] if len(q) > 1 else ""
        close = _close(name, cols)
        lines = [f"There's no column called ‘{name}’" + (f" (in the {where} part)." if where else ".")]
        if close:
            lines.append(f"Did you mean {_quote_names(close)}?")
        tabs = [t for t in tables if re.search(rf"\b{re.escape(t)}\b", s, re.I)]
        for t in tabs[:2]:
            lines.append(f"Columns of {t}: {_quote_names(tables[t])}.")
        if not tabs:
            lines.append("Tip: DESCRIBE table_name lists a table's columns.")
        return lines
    if code == 1136:
        return ["The number of values doesn't match the number of columns in this row.",
                "Count both lists: every column you name needs exactly one value, in the same order. With no "
                "column list, you must give a value for every column of the table."]
    if code == 1062:
        if len(q) == 1:                                      # other engines: only the column is known
            q = ["", q[0]]
        key = q[1] if len(q) > 1 else "a unique key"
        if key.endswith(".PRIMARY") or key == "PRIMARY":
            key = f"the primary key of {key.split('.')[0]}" if "." in key else "the primary key"
        else:
            key = f"the unique key {key}" if key != "a unique key" else key
        val = f"‘{q[0]}’" if q and q[0] else "that value"
        return [f"Duplicate: {val} is already used, and {key} must be unique "
                f"(no two rows may share it).",
                "Next: use a different value, or leave an AUTO_INCREMENT column out so MySQL picks the next "
                "number."]
    if code == 1048:
        return [f"The column {q[0] if q else ''} can't be empty (it's NOT NULL), but this statement gives it NULL.",
                "Next: give it a real value."]
    if code == 1364:
        return [f"The column {q[0] if q else ''} has no default value and you didn't give it one.",
                "Next: include that column (and a value) in your INSERT."]
    if code in (1366, 1292, 1265):
        return [f"Wrong kind of value: {msg.split(':')[0] if ':' in msg else msg}.",
                "Check the column's type (DESCRIBE the table): numbers go in INT/DECIMAL columns, dates are "
                "written 'YYYY-MM-DD'."]
    if code == 1406:
        return [f"The value is too long for column {q[0] if q else ''}.",
                "Next: shorten the value, or make the column longer (ALTER TABLE … MODIFY)."]
    if code == 1452:
        return ["This row points at a parent row that doesn't exist (a FOREIGN KEY check failed).",
                "Next: insert the parent row first, or use an id that's already in the parent table."]
    if code == 1451:
        return ["Other rows still point at this one (a FOREIGN KEY protects it), so it can't be deleted or "
                "changed.",
                "Next: delete or change the child rows first — or look up ON DELETE CASCADE."]
    if code == 1052:
        return [f"The column {q[0] if q else ''} exists in more than one of the joined tables, so MySQL doesn't "
                f"know which one you mean.",
                "Next: put the table name (or its alias) and a dot in front of it."]
    if code == 1055:
        return ["With GROUP BY, every selected column must either be in the GROUP BY list or be inside a total "
                "like COUNT()/SUM()/MAX().",
                "Next: add that column to GROUP BY, or wrap it in a total."]
    if code == 1111:
        return ["Totals like COUNT/SUM can't be used in WHERE (WHERE looks at single rows, before grouping).",
                "Next: filter on totals with HAVING, after GROUP BY."]
    if code == 1242:
        return ["The sub-query returned more than one row, but it's used where only one value fits (like = ).",
                "Next: make it return one row (a WHERE or LIMIT 1), or use IN instead of =."]
    if code == 1241:
        return ["A sub-query here must return exactly one column.",
                "Next: select a single column inside the brackets."]
    if code == 1248:
        return ["A sub-query in FROM needs a name (an alias).",
                "Next: after its closing bracket, add AS and a short name."]
    if code == 1222:
        return ["Both sides of a UNION must select the same number of columns."]
    if code == 1060:
        return [f"The column {q[0] if q else ''} is listed twice — column names must be unique in a table."]
    if code == 1068:
        return ["A table can have only one PRIMARY KEY. If the key is made of two columns, list both inside one "
                "PRIMARY KEY (…)."]
    if code == 1075:
        return ["An AUTO_INCREMENT column must be a key — usually the PRIMARY KEY."]
    if code == 1051:
        return [f"There's no table {q[0] if q else ''} to drop.",
                "Next: check the name (SHOW TABLES), or look up “DROP TABLE IF EXISTS”."]
    if code == 1008:
        return ["There's no such database to drop. Look up “DROP DATABASE IF EXISTS”."]
    if code == 1091:
        return [f"Nothing called {q[0] if q else 'that'} exists to drop. SHOW CREATE TABLE shows the real "
                f"column/index names."]
    if code in (1215, 1822, 6125):
        return ["The FOREIGN KEY can't be made: the referenced column must be a PRIMARY KEY or have an index, "
                "and both columns must have exactly the same type (INT vs INT UNSIGNED counts as different)."]
    if code == 3819:
        return [f"A CHECK rule refused this value: {msg}.", "Next: use a value that passes the rule."]
    if code in (1044, 1045, 1142, 1143, 1227):
        return ["Your MySQL user isn't allowed to do this.",
                "Next: connect as a user with the right privilege (⌥K Connections), or ask for a GRANT."]
    if code in (1205, 1213):
        return ["Another open transaction holds a lock on these rows (often another window/tab with "
                "auto-commit off).",
                "Next: Commit or Rollback the other session, then run this again."]
    if code == 1093:
        return ["MySQL can't change a table and read the same table in a sub-query of the same statement.",
                "Next: wrap the sub-query in one more SELECT (a derived table), or do it in two steps."]
    if code in (1305, 1630):
        if re.search(r"\b\w+\s+\(", s):
            return ["A function name must touch its bracket — no space between the name and ‘(’.",
                    f"MySQL said: {msg}"]
        return [f"That function/procedure doesn't exist: {msg}.", "Check the spelling."]
    if code in (2006, 2013, 4031):
        return ["The connection to the server was lost. sql reconnects by itself — run it again."]
    return []


def word_is_unquoted_value(name: str, stmt: str) -> bool:
    """INSERT … VALUES (5, nani, 21): ‘nani’ is meant as text, not a column."""
    m = re.search(r"\bVALUES\s*\((.*)\)", stmt, re.I | re.S)
    if m and re.search(rf"(^|[,(\s]){re.escape(name)}\s*(,|\)|$)", m.group(1)):
        return True
    return bool(re.search(rf"=\s*{re.escape(name)}\b", stmt)) and name[:1].islower() and \
        not re.search(rf"\.\s*{re.escape(name)}\b", stmt)


# =====================================================================
#  PostgreSQL, SQLite and SQL Server: translate their errors to the
#  matching MySQL case, so every engine gets the same plain-English help
# =====================================================================

_PG = {"42601": 1064, "42P01": 1146, "42703": 1054, "42P07": 1050, "42P04": 1007, "3D000": 1049,
       "23505": 1062, "23502": 1048, "23503": 1452, "22P02": 1366, "22007": 1292, "22008": 1292,
       "22001": 1406, "42803": 1055, "42883": 1305, "42702": 1052, "21000": 1242, "42501": 1142,
       "23514": 3819, "42P06": 1007, "40P01": 1213, "55P03": 1205}

_MS = {102: 1064, 156: 1064, 105: 1064, 208: 1146, 207: 1054, 2714: 1050, 1801: 1007, 911: 1049,
       2627: 1062, 2601: 1062, 515: 1048, 8152: 1406, 2628: 1406, 245: 1366, 8114: 1366, 241: 1292,
       8120: 1055, 147: 1111, 209: 1052, 512: 1242, 110: 1136, 109: 1136, 213: 1136, 195: 1305,
       229: 1142, 262: 1142, 1205: 1213, 3701: 1051}

_SQLITE = [(r'near "(.*?)": syntax error', 1064), (r"incomplete input", 1064), (r"unrecognized token", 1064),
           (r"no such table: (\S+)", 1146), (r"no such column: (\S+)", 1054),
           (r"table (\S+) already exists", 1050), (r"UNIQUE constraint failed: (\S+)", 1062),
           (r"NOT NULL constraint failed: (\S+)", 1048), (r"FOREIGN KEY constraint failed", 1452),
           (r"CHECK constraint failed", 3819), (r"ambiguous column name: (\S+)", 1052),
           (r"has (\d+) columns but (\d+) values", 1136), (r"values for \d+ columns", 1136),
           (r"misuse of aggregate", 1111), (r"no such function: (\S+)", 1305),
           (r"database is locked", 1205)]

_NAMES = {"postgres": "PostgreSQL", "sqlite": "SQLite", "mssql": "SQL Server"}


def translate(engine: str, e: Exception) -> tuple[int | None, str]:
    """(matching MySQL error code, a MySQL-style message) for another engine's error, or (None, '')."""
    a = getattr(e, "args", ())
    if engine == "postgres":
        state = getattr(e, "sqlstate", "") or ""
        diag = getattr(e, "diag", None)
        msg = (getattr(diag, "message_primary", None) or str(e)).strip()
        if state == "25P02":
            return -1, msg
        code = _PG.get(state)
        if state == "42601" and re.search(r"more (expressions|target columns)", msg):
            code = 1136
        if state == "23503" and "still referenced" in msg:
            code = 1451
        names = re.findall(r'"([^"]+)"', msg)
        if code == 1064:
            m = re.search(r'at or near "(.*?)"', msg)
            return code, (f"near '{m.group(1)}' at line 1" if m else "near '' at line 1")
        return code, " ".join(f"'{n}'" for n in names) or msg
    if engine == "mssql":
        num = a[0] if a and isinstance(a[0], int) else None
        raw = a[1] if len(a) > 1 else str(e)
        msg = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)
        code = _MS.get(num)
        if num == 547:
            code = 3819 if "CHECK" in msg else (1451 if "DELETE" in msg or "REFERENCE" in msg and "DELETE" in msg
                                                else 1452)
        if code == 1064:
            m = re.search(r"near (?:the keyword )?'(.*?)'", msg)
            return code, (f"near '{m.group(1)}' at line 1" if m else "near '' at line 1")
        return code, " ".join(f"'{n}'" for n in re.findall(r"'([^']+)'", msg)) or msg
    msg = str(e)                                                      # sqlite3
    for pat, code in _SQLITE:
        m = re.search(pat, msg, re.I)
        if m:
            if code == 1064:
                return code, (f"near '{m.group(1)}' at line 1" if m.groups() else "near '' at line 1")
            names = [g.split(".")[-1] for g in m.groups() if g and not g.isdigit()]
            return code, " ".join(f"'{n}'" for n in names) or msg
    return None, ""


def explain_other(engine: str, e: Exception, stmt: str, schema=None, current_db: str = "") -> list[str]:
    """Hint lines for a PostgreSQL / SQLite / SQL Server error (same help as for MySQL)."""
    code, msg = translate(engine, e)
    name = _NAMES.get(engine, "The database")
    if code == -1:
        return [f"An earlier statement in this transaction failed, and {name} now ignores everything until the "
                f"transaction ends.", "Next: press ↶ Rollback (or run ROLLBACK), then run your statements again."]
    if code is None:
        return []
    hints = explain(code, msg, stmt, schema, current_db)
    out = []
    for h in hints:
        h = h.replace("MySQL", name)
        if engine != "mysql":
            h = h.replace("⌥D (or a USE statement)", "⌥D").replace("SHOW DATABASES", "the ⌥D list")
        out.append(h)
    return out
