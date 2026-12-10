"""Context help: explains the SQL word under the cursor (like Workbench's Context Help).

Plain-English notes for beginners first, then MySQL's own reference text from the
server's help tables (mysql.help_topic — the same text as `HELP 'SELECT'`)."""

from __future__ import annotations

import re

from rich.text import Text

import design

# Short plain-English meaning of common words (the server's help is the full reference).
PLAIN = {
    "SELECT": "Reads rows. SELECT columns FROM table — pick which columns you want to see.",
    "FROM": "Says which table(s) the rows come from.",
    "WHERE": "Keeps only the rows where the condition is true. Runs before GROUP BY.",
    "GROUP BY": "Puts rows with the same value together into one group, so COUNT/SUM/AVG work per group.",
    "HAVING": "Like WHERE, but for groups: filters after GROUP BY (e.g. HAVING COUNT(*) > 2).",
    "ORDER BY": "Sorts the result. ASC = small→big (default), DESC = big→small.",
    "LIMIT": "Returns only the first N rows (LIMIT 10). LIMIT 5 OFFSET 10 skips 10 first.",
    "OFFSET": "Skips this many rows before returning (used with LIMIT for paging).",
    "DISTINCT": "Removes duplicate rows from the result.",
    "AS": "Gives a column or table a new (shorter) name in this query: COUNT(*) AS total.",
    "JOIN": "Combines rows from two tables where the ON condition matches. Plain JOIN = INNER JOIN.",
    "INNER JOIN": "Only rows that have a match in BOTH tables.",
    "LEFT JOIN": "All rows of the left table, plus matches from the right (NULL where there is no match).",
    "RIGHT JOIN": "All rows of the right table, plus matches from the left (NULL where there is no match).",
    "CROSS JOIN": "Every row paired with every row (rows × rows). Rarely what you want.",
    "ON": "The matching rule of a JOIN, usually child.parent_id = parent.id.",
    "USING": "JOIN shortcut when both tables have the same column name: JOIN b USING (id).",
    "UNION": "Stacks two SELECT results on top of each other (removes duplicates; UNION ALL keeps them).",
    "AND": "Both conditions must be true.",
    "OR": "At least one condition must be true. Use brackets when mixing with AND.",
    "NOT": "Turns true into false (NOT IN, NOT LIKE, NOT EXISTS…).",
    "IN": "Matches any value in a list: city IN ('Hyd', 'Blr'). Also works with a subquery.",
    "BETWEEN": "A range, both ends included: marks BETWEEN 40 AND 60.",
    "LIKE": "Text pattern: % = any characters, _ = exactly one. name LIKE 'Ra%' starts with Ra.",
    "IS NULL": "Tests for a missing value. (= NULL never works — NULL isn't equal to anything.)",
    "NULL": "Means 'no value / unknown'. Test it with IS NULL / IS NOT NULL, never = NULL.",
    "EXISTS": "True if the subquery returns at least one row.",
    "CASE": "If/else inside a query: CASE WHEN marks >= 35 THEN 'pass' ELSE 'fail' END.",
    "COUNT": "Counts rows. COUNT(*) counts all rows; COUNT(col) skips NULLs.",
    "SUM": "Adds up a number column (per group with GROUP BY).",
    "AVG": "Average of a number column (NULLs are ignored).",
    "MIN": "Smallest value.",
    "MAX": "Largest value.",
    "COALESCE": "Returns the first value that isn't NULL: COALESCE(phone, 'none').",
    "IFNULL": "IFNULL(x, y): y when x is NULL, else x.",
    "CONCAT": "Joins text together: CONCAT(first, ' ', last).",
    "NOW": "The current date and time.",
    "INSERT": "Adds new rows: INSERT INTO table (cols) VALUES (...).",
    "INTO": "Names the table you insert into (or the variables/file a SELECT writes to).",
    "VALUES": "The row values to insert, one (...) per row.",
    "UPDATE": "Changes existing rows: UPDATE t SET col = value WHERE … — forget WHERE and every row changes!",
    "SET": "In UPDATE: which columns get which new values. Also SET @var = … for variables.",
    "DELETE": "Removes rows: DELETE FROM t WHERE … — without WHERE it deletes every row.",
    "TRUNCATE": "Empties a whole table at once (faster than DELETE, can't be rolled back).",
    "CREATE TABLE": "Makes a new table: its columns, their types, and keys.",
    "CREATE": "Makes something new: a DATABASE, TABLE, VIEW, INDEX, PROCEDURE, USER…",
    "ALTER TABLE": "Changes a table: ADD/DROP/MODIFY a column, add a key or index.",
    "ALTER": "Changes an existing object (table, user, view…).",
    "DROP": "Deletes an object completely (table, database, view…) — with all its data.",
    "DATABASE": "A folder of tables (MySQL also calls it a schema).",
    "USE": "Picks the default database for the following statements.",
    "PRIMARY KEY": "The column (or columns) that uniquely identifies each row. Never NULL, never repeated.",
    "FOREIGN KEY": "Makes a column point to a row in another table; MySQL refuses values that don't exist there.",
    "REFERENCES": "The table(column) a FOREIGN KEY points to.",
    "UNIQUE": "No two rows may have the same value in this column.",
    "INDEX": "A sorted lookup structure that makes searching a column fast (like a book's index).",
    "AUTO_INCREMENT": "MySQL fills in the next number (1, 2, 3…) for new rows.",
    "DEFAULT": "The value used when an INSERT doesn't give one.",
    "NOT NULL": "This column must always have a value.",
    "INT": "Whole numbers (about ±2.1 billion).",
    "VARCHAR": "Text up to a maximum length: VARCHAR(50).",
    "CHAR": "Fixed-length text (padded with spaces).",
    "TEXT": "Long text (up to 64 KB).",
    "DECIMAL": "Exact numbers with decimals, for money: DECIMAL(10,2).",
    "DATE": "A date: '2026-12-10'.",
    "DATETIME": "Date and time: '2026-12-10 14:30:00'.",
    "BOOLEAN": "Stored as TINYINT(1): 1 = true, 0 = false.",
    "JSON": "Stores a JSON document; read parts with col->'$.key'.",
    "VIEW": "A saved SELECT you can query like a table.",
    "PROCEDURE": "A saved program on the server; run it with CALL name(…).",
    "CALL": "Runs a stored procedure.",
    "TRIGGER": "Code that runs by itself BEFORE/AFTER an INSERT, UPDATE or DELETE on a table.",
    "START TRANSACTION": "Starts a transaction: following changes are saved only at COMMIT (or undone by ROLLBACK).",
    "BEGIN": "Same as START TRANSACTION (outside stored programs).",
    "COMMIT": "Saves every change made since the transaction started.",
    "ROLLBACK": "Undoes every change made since the transaction started.",
    "SAVEPOINT": "A named point inside a transaction you can ROLLBACK TO.",
    "GRANT": "Gives a user permissions: GRANT SELECT ON db.* TO 'ravi'@'localhost'.",
    "REVOKE": "Takes permissions away from a user.",
    "EXPLAIN": "Shows HOW MySQL will run a query (which indexes, how many rows) without running it.",
    "SHOW": "Lists things: SHOW DATABASES, SHOW TABLES, SHOW COLUMNS FROM t…",
    "DESCRIBE": "Lists a table's columns and types (same as SHOW COLUMNS).",
    "WITH": "Names a subquery (a CTE) so you can use it like a table in the main query.",
    "OVER": "Makes a window function: a calculation across related rows without grouping them away.",
    "PARTITION BY": "In a window function: restart the calculation for each group.",
    "ROW_NUMBER": "Window function: 1, 2, 3… for each row in its partition.",
    "RANK": "Window function: ranking with gaps on ties (1, 1, 3).",
    "DENSE_RANK": "Window function: ranking without gaps on ties (1, 1, 2).",
}

TWO_WORD = {"GROUP BY", "ORDER BY", "INNER JOIN", "LEFT JOIN", "RIGHT JOIN", "CROSS JOIN", "IS NULL",
            "PRIMARY KEY", "FOREIGN KEY", "NOT NULL", "CREATE TABLE", "ALTER TABLE", "START TRANSACTION",
            "PARTITION BY", "INSERT INTO", "DELETE FROM", "CREATE DATABASE", "DROP TABLE", "CREATE VIEW",
            "CREATE INDEX", "CREATE PROCEDURE", "CREATE TRIGGER", "CREATE USER", "DROP DATABASE", "SHOW TABLES",
            "LEFT OUTER", "UNION ALL", "IS NOT", "NOT IN", "NOT EXISTS"}

WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def words_at(text: str, row: int, col: int) -> list[str]:
    """Candidate topics for the cursor position, most specific first."""
    lines = text.split("\n")
    if row >= len(lines):
        return []
    line = lines[row]
    spans = [(m.start(), m.end(), m.group(0)) for m in WORD.finditer(line)]
    idx = next((i for i, (a, b, _) in enumerate(spans) if a <= col <= b), None)
    if idx is None:
        return []
    w = spans[idx][2].upper()
    out = []
    if idx + 1 < len(spans):
        pair = f"{w} {spans[idx + 1][2].upper()}"
        if pair in TWO_WORD or pair in PLAIN:
            out.append(pair)
    if idx > 0:
        pair = f"{spans[idx - 1][2].upper()} {w}"
        if pair in TWO_WORD or pair in PLAIN:
            out.append(pair)
    out.append(w)
    return out


class HelpIndex:
    """mysql.help_topic names, loaded once; topic text fetched on demand and cached."""

    def __init__(self) -> None:
        self.names: set[str] | None = None
        self.cache: dict[str, tuple[str, str, str]] = {}

    def load(self, db) -> None:
        if self.names is None:
            try:
                _, rows = db.query("SELECT UPPER(name) FROM mysql.help_topic")
                self.names = {r[0] for r in rows}
            except Exception:
                self.names = set()

    def topic(self, db, name: str):
        if name in self.cache:
            return self.cache[name]
        try:
            _, rows = db.query("SELECT name, description, example FROM mysql.help_topic WHERE UPPER(name) = %s",
                               (name,))
        except Exception:
            rows = []
        self.cache[name] = rows[0] if rows else None
        return self.cache[name]

    def lookup(self, db, cands: list[str]):
        """(topic name shown, plain text or '', reference (name, description, example) or None)."""
        self.load(db)
        plain_hit = next((c for c in cands if c in PLAIN), None)
        ref = None
        for c in cands:
            name = {"INNER JOIN": "JOIN", "LEFT JOIN": "JOIN", "RIGHT JOIN": "JOIN", "CROSS JOIN": "JOIN",
                    "INSERT INTO": "INSERT", "DELETE FROM": "DELETE", "IS NULL": "IS NULL",
                    "START TRANSACTION": "START TRANSACTION", "UNION ALL": "UNION",
                    "GROUP BY": "SELECT", "ORDER BY": "SELECT", "WHERE": "SELECT", "HAVING": "SELECT",
                    "LIMIT": "SELECT", "FROM": "SELECT", "DISTINCT": "SELECT", "OFFSET": "SELECT",
                    "COMMIT": "START TRANSACTION", "ROLLBACK": "START TRANSACTION", "BEGIN": "START TRANSACTION",
                    "ON": "JOIN", "USING": "JOIN", "PRIMARY KEY": "CREATE TABLE", "FOREIGN KEY": "FOREIGN KEY",
                    "NOT NULL": "CREATE TABLE", "AUTO_INCREMENT": "CREATE TABLE", "DEFAULT": "CREATE TABLE",
                    "VALUES": "INSERT", "SET": "UPDATE", "INTO": "INSERT", "OVER": "WINDOW FUNCTION CONCEPTS AND SYNTAX",
                    "PARTITION BY": "WINDOW FUNCTION CONCEPTS AND SYNTAX", "AND": "AND", "OR": "OR",
                    "VIEW": "CREATE VIEW", "PROCEDURE": "CREATE PROCEDURE", "TRIGGER": "CREATE TRIGGER",
                    "INDEX": "CREATE INDEX", "DATABASE": "CREATE DATABASE"}.get(c, c)
            for n in (name, c):
                if self.names and n in self.names:
                    ref = self.topic(db, n)
                    if ref:
                        break
            if ref:
                break
        shown = plain_hit or (ref[0].upper() if ref else (cands[-1] if cands else ""))
        return shown, PLAIN.get(plain_hit, "") if plain_hit else "", ref


def render(shown: str, plain: str, ref) -> Text:
    t = Text()
    if not shown:
        t.append("Put the cursor on a SQL word (SELECT, JOIN, GROUP BY, COUNT…) to see what it means.",
                 style=design.MUTED)
        return t
    t.append(f"{shown}\n", style=f"bold {design.ORANGE}")
    if plain:
        t.append(plain + "\n", style=design.TEXT)
    if not ref:
        if not plain:
            t.append("No help for this word — it's probably a table, column or value name.\n", style=design.MUTED)
        return t
    name, desc, example = ref
    desc = desc or ""
    url = ""
    m = re.search(r"\n?URL:\s*(\S+)\s*$", desc)
    if m:
        url = m.group(1)
        desc = desc[:m.start()]
    if desc.startswith("Syntax:"):
        body = desc[len("Syntax:"):].lstrip("\n")
        parts = body.split("\n\n", 1)
        t.append(f"\nMySQL reference · {name}\n", style=f"bold {design.BLUE}")
        t.append("Syntax\n", style=f"bold {design.MUTED}")
        t.append(parts[0].rstrip() + "\n", style=design.LAVENDER)
        if len(parts) > 1:
            t.append("\n" + parts[1].strip() + "\n", style=design.TEXT)
    else:
        t.append(f"\nMySQL reference · {name}\n", style=f"bold {design.BLUE}")
        t.append(desc.strip() + "\n", style=design.TEXT)
    if example and example.strip():
        t.append("\nExample\n", style=f"bold {design.MUTED}")
        t.append(example.strip() + "\n", style=design.MINT)
    if url:
        t.append(f"\n{url}\n", style=f"underline {design.BLUE}")
    return t
