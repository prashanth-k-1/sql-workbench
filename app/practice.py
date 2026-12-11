"""Practice mode: exercises on a small shop database, checked automatically.

The lab database (sql_practice_lab) belongs to this app and can be reset at any time. You write the query
in the editor; ✔ Check runs the statement at the cursor on the lab and compares its result with the
expected one. The expected query is never shown — hints are given in words only."""

from __future__ import annotations

import datetime as dt
import decimal
import re

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

import sqlite3

import connections as cx
import db
import design
import editor_tools as et
import engines
import prefs
from paths import DATA, keys

LAB = "sql_practice_lab"
LAB_FILE = DATA / "practice_lab.sqlite"        # used when there's no MySQL: same exercises on SQLite
LAB_ID = "practice-lab"


def on_sqlite() -> bool:
    """True when practice runs on the built-in SQLite lab (active connection isn't MySQL)."""
    return not engines.is_mysql(db.ACTIVE)


def lab_profile() -> dict:
    """The saved SQLite connection for the practice lab (created on first use)."""
    data = cx.load()
    p = cx.find(data, LAB_ID)
    if not p:
        p = cx.new_profile("🎓 Practice lab (SQLite)")
        p.update(id=LAB_ID, engine="sqlite", file=str(LAB_FILE), schema=str(LAB_FILE),
                 description="Built-in practice database — works without any server")
        data["profiles"].append(p)
        cx.save(data)
    return p

SCHEMA = """
CREATE TABLE customers (id INT PRIMARY KEY, name VARCHAR(40) NOT NULL, city VARCHAR(30), joined DATE);
CREATE TABLE products (id INT PRIMARY KEY, name VARCHAR(40) NOT NULL, category VARCHAR(20), price DECIMAL(8,2));
CREATE TABLE orders (id INT PRIMARY KEY, customer_id INT NOT NULL, order_date DATE,
                     FOREIGN KEY (customer_id) REFERENCES customers(id));
CREATE TABLE order_items (order_id INT, product_id INT, qty INT, PRIMARY KEY (order_id, product_id),
                          FOREIGN KEY (order_id) REFERENCES orders(id),
                          FOREIGN KEY (product_id) REFERENCES products(id));
INSERT INTO customers VALUES
 (1,'Asha','Hyderabad','2025-01-10'),(2,'Ravi','Bengaluru','2025-02-03'),(3,'Anil','Hyderabad','2025-03-15'),
 (4,'Meena','Chennai','2025-04-01'),(5,'Kiran',NULL,'2025-04-20'),(6,'Divya','Mumbai','2025-05-11'),
 (7,'Arjun','Bengaluru','2025-06-30'),(8,'Sneha','Hyderabad','2025-07-07'),(9,'Vikram','Pune',NULL),
 (10,'Lakshmi',NULL,'2025-09-09'),(11,'Abdul','Chennai','2025-10-21'),(12,'Priya','Mumbai','2025-11-02');
INSERT INTO products VALUES
 (1,'Notebook','Stationery',45.00),(2,'Gel Pen','Stationery',20.00),(3,'Backpack','Bags',1299.00),
 (4,'Water Bottle','Kitchen',349.00),(5,'Lunch Box','Kitchen',499.00),(6,'SQL Basics','Books',599.00),
 (7,'Python Crash','Books',799.00),(8,'Puzzle Cube','Toys',199.00),(9,'Toy Car','Toys',249.00),
 (10,'Desk Lamp','Home',899.00),(11,'Data Science','Books',999.00);
INSERT INTO orders VALUES
 (1,1,'2026-01-05'),(2,2,'2026-01-18'),(3,1,'2026-02-02'),(4,3,'2026-02-14'),(5,4,'2026-03-01'),
 (6,6,'2026-03-05'),(7,2,'2026-03-12'),(8,8,'2026-03-28'),(9,1,'2026-04-02'),(10,7,'2026-04-15'),
 (11,11,'2026-04-30'),(12,6,'2026-05-06');
INSERT INTO order_items VALUES
 (1,1,3),(1,2,5),(1,6,1),(2,3,1),(3,7,1),(3,2,2),(4,8,2),(4,9,1),(5,4,2),(5,5,1),(6,10,1),(6,11,1),
 (7,1,4),(7,6,2),(8,3,1),(9,5,2),(9,4,1),(10,7,1),(10,11,1),(11,8,3),(12,2,10),(12,1,10);
"""

# id, topic, task, expected (hidden), ordered, hints, kind
EXERCISES = [
    ("b1", "Basics", "Show every column of every customer.",
     "SELECT * FROM customers", False,
     ["You want all columns: there's a one-character shortcut for that.",
      "The table is called customers."]),
    ("b2", "Basics", "Show only the name and city of each customer.",
     "SELECT name, city FROM customers", False,
     ["List the column names you want after SELECT, separated by commas."]),
    ("b3", "Basics", "Show the customers who live in Hyderabad (all columns).",
     "SELECT * FROM customers WHERE city = 'Hyderabad'", False,
     ["Filtering rows is done with WHERE.", "Text values go in single quotes."]),
    ("b4", "Basics", "Show the name and price of products that cost more than 500.",
     "SELECT name, price FROM products WHERE price > 500", False,
     ["Use a comparison in WHERE. Numbers don't need quotes."]),
    ("b5", "Sorting", "Show every product's name and price, most expensive first.",
     "SELECT name, price FROM products ORDER BY price DESC", True,
     ["Sorting is ORDER BY.", "Biggest first is the descending direction."]),
    ("b6", "Sorting", "Show the 3 cheapest products (name, price), cheapest first.",
     "SELECT name, price FROM products ORDER BY price LIMIT 3", True,
     ["Sort first, then keep only the first few rows.", "Look up LIMIT."]),
    ("b7", "Filtering", "Show the customers whose name starts with the letter A (all columns).",
     "SELECT * FROM customers WHERE name LIKE 'A%'", False,
     ["Pattern matching on text uses LIKE.", "In a LIKE pattern, % means “anything after this”."]),
    ("b8", "Filtering", "Show the name and category of products in the Books or Toys categories.",
     "SELECT name, category FROM products WHERE category IN ('Books','Toys')", False,
     ["Two equality tests joined with OR work.", "There's also a shorter keyword that takes a list of values."]),
    ("b9", "Filtering", "Show the orders placed in March 2026 (all columns).",
     "SELECT * FROM orders WHERE order_date BETWEEN '2026-03-01' AND '2026-03-31'", False,
     ["Dates are written 'YYYY-MM-DD' in quotes.", "A range of values: look up BETWEEN … AND …."]),
    ("b10", "Filtering", "Show the customers who have no city recorded (all columns).",
     "SELECT * FROM customers WHERE city IS NULL", False,
     ["A missing value is NULL.", "= NULL never matches anything; NULL needs its own test with IS."]),
    ("b11", "Filtering", "List each different city customers live in, once each (leave out missing cities).",
     "SELECT DISTINCT city FROM customers WHERE city IS NOT NULL", False,
     ["Removing repeated rows from a result: look up DISTINCT.", "Missing cities are NULL — filter them out."]),
    ("a1", "Totals", "How many customers are there? (one number)",
     "SELECT COUNT(*) FROM customers", False,
     ["Counting rows is a total (an aggregate function)."]),
    ("a2", "Totals", "What is the average product price, rounded to 2 decimals? (one number)",
     "SELECT ROUND(AVG(price), 2) FROM products", False,
     ["Average is AVG.", "Rounding is ROUND(value, decimals)."]),
    ("a3", "Grouping", "How many customers live in each city? Show city and count, leaving out missing cities.",
     "SELECT city, COUNT(*) FROM customers WHERE city IS NOT NULL GROUP BY city", False,
     ["One result row per city means grouping: GROUP BY.", "Select the city and a COUNT."]),
    ("a4", "Grouping", "Which categories have more than 2 products? Show category and count.",
     "SELECT category, COUNT(*) FROM products GROUP BY category HAVING COUNT(*) > 2", False,
     ["Group by category first.", "A filter on a total can't go in WHERE — look up HAVING."]),
    ("a5", "Grouping", "Total quantity sold of each product: show product_id and the total quantity.",
     "SELECT product_id, SUM(qty) FROM order_items GROUP BY product_id", False,
     ["The quantities are in order_items.", "Adding up is SUM, one row per product."]),
    ("j1", "Joins", "Show each order's id with the name of the customer who placed it.",
     "SELECT o.id, c.name FROM orders o JOIN customers c ON c.id = o.customer_id", False,
     ["The customer's name is in another table: you need a JOIN.",
      "Match orders.customer_id with customers.id in the ON part."]),
    ("j2", "Joins", "For order 1, show each product's name and the quantity ordered.",
     "SELECT p.name, i.qty FROM order_items i JOIN products p ON p.id = i.product_id WHERE i.order_id = 1",
     False,
     ["Quantities live in order_items, names in products.", "Join them on the product id, then filter order 1."]),
    ("j3", "Joins", "Show every customer's name and how many orders they placed — include customers with 0 orders.",
     "SELECT c.name, COUNT(o.id) FROM customers c LEFT JOIN orders o ON o.customer_id = c.id GROUP BY c.id, c.name",
     False,
     ["A normal JOIN drops customers with no orders — look up LEFT JOIN.",
      "COUNT of a column from the orders side counts 0 for no matches (COUNT(*) would count 1)."]),
    ("j4", "Joins", "Show the names of customers who never placed an order.",
     "SELECT c.name FROM customers c LEFT JOIN orders o ON o.customer_id = c.id WHERE o.id IS NULL", False,
     ["LEFT JOIN keeps every customer; where there's no order, the order columns are NULL.",
      "(Another way: NOT IN or NOT EXISTS with a sub-query.)"]),
    ("j5", "Joins", "Total money spent by each customer who ordered (name, total = price × qty), biggest first.",
     "SELECT c.name, SUM(p.price * i.qty) AS total FROM customers c JOIN orders o ON o.customer_id = c.id "
     "JOIN order_items i ON i.order_id = o.id JOIN products p ON p.id = i.product_id GROUP BY c.id, c.name "
     "ORDER BY total DESC", True,
     ["This needs four tables: customers → orders → order_items → products.",
      "Multiply price by qty inside SUM, group per customer, then sort."]),
    ("s1", "Sub-queries", "Show the name and price of products priced above the average price.",
     "SELECT name, price FROM products WHERE price > (SELECT AVG(price) FROM products)", False,
     ["You can't use AVG directly in WHERE.", "Work out the average in a sub-query in brackets, and compare with it."]),
    ("s2", "Sub-queries", "Show the most expensive product in each category (category, name, price).",
     "SELECT category, name, price FROM products p WHERE price = "
     "(SELECT MAX(price) FROM products q WHERE q.category = p.category)", False,
     ["For each product, compare its price with the highest price of ITS category.",
      "A sub-query can refer to the outer row (a correlated sub-query)."]),
    ("i1", "Indexes", "Orders are often searched by order_date. Add an index so a search on order_date uses it.",
     "INDEX:orders:order_date", False,
     ["Indexes are made with CREATE INDEX name ON table (column).",
      "Then EXPLAIN SELECT * FROM orders WHERE order_date = '2026-03-05' should show it under key."]),
]
BY_ID = {e[0]: e for e in EXERCISES}


# ---- the lab database ----

def lab_exists() -> bool:
    if on_sqlite():
        return LAB_FILE.exists()
    return LAB in db.databases()


def reset_lab() -> None:
    if on_sqlite():
        LAB_FILE.unlink(missing_ok=True)
        c = sqlite3.connect(LAB_FILE)
        c.execute("PRAGMA foreign_keys = ON")
        for _a, _b, stmt in et.split_sql(SCHEMA):
            c.execute(stmt)
        c.commit()
        c.close()
        return
    db.execute(f"DROP DATABASE IF EXISTS `{LAB}`")
    db.execute(f"CREATE DATABASE `{LAB}` CHARACTER SET utf8mb4")
    with db.conn(LAB) as c, c.cursor() as cur:
        for _a, _b, stmt in et.split_sql(SCHEMA):
            cur.execute(stmt)
        c.commit()


# ---- checking ----

def _norm(v):
    if isinstance(v, (decimal.Decimal, float)):
        return f"{float(v):.2f}"
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    if isinstance(v, bytes):
        return v.decode(errors="replace")
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{float(v):.2f}"
    return v


def _rows(cur, sql: str):
    cur.execute(sql)
    rows = cur.fetchall() if cur.description else []
    return [tuple(_norm(x) for x in r) for r in rows], len(cur.description or [])


def check(ex_id: str, user_sql: str) -> tuple[bool, list[str]]:
    """(passed, feedback lines in words)."""
    ex = BY_ID[ex_id]
    stmts = [s for _a, _b, s in et.split_sql(user_sql) if s.strip()]
    if not stmts:
        return False, ["The editor has no statement at the cursor. Write your query, put the cursor in it, "
                       "then press ✔ Check."]
    sql = stmts[-1]
    if on_sqlite():
        return _check_sqlite(ex, stmts, sql)
    with db.conn(LAB) as c:
        c.autocommit(False)
        with c.cursor() as cur:
            if ex[3].startswith("INDEX:"):
                _, table, col = ex[3].split(":")
                try:
                    for s in stmts:
                        cur.execute(s)
                    c.commit()
                except Exception as e:
                    if not (getattr(e, "args", None) and e.args[0] == 1061):   # 1061: that index already exists
                        return False, [f"MySQL refused it: {e.args[1] if len(e.args) > 1 else e}"]
                cur.execute("SELECT INDEX_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA=%s AND "
                            "TABLE_NAME=%s AND COLUMN_NAME=%s AND SEQ_IN_INDEX=1", (LAB, table, col))
                found = cur.fetchone()
                if found:
                    return True, [f"✓ The index {found[0]} starts with {col}, so a search on {col} can jump straight "
                                  f"to the matching rows. (On a table this tiny MySQL may still read every row — "
                                  f"EXPLAIN shows it under possible_keys.)"]
                return False, [f"There's no index starting with {col} on {table} yet.",
                               "The index must be on the orders table and on the order_date column."]
            try:
                got, ncols = _rows(cur, sql)
            except Exception as e:
                c.rollback()
                return False, [f"MySQL refused it: {e.args[1] if len(e.args) > 1 else e}",
                               "Fix the error first (the hint under the error in Output helps)."]
            c.rollback()
            want, wcols = _rows(cur, ex[3])
    return _compare(ex, got, ncols, want, wcols)


def _check_sqlite(ex, stmts, sql):
    c = sqlite3.connect(LAB_FILE)
    try:
        cur = c.cursor()
        if ex[3].startswith("INDEX:"):
            _, table, col = ex[3].split(":")
            try:
                for s in stmts:
                    cur.execute(s)
                c.commit()
            except Exception as e:
                if "already exists" not in str(e):
                    return False, [f"SQLite refused it: {e}"]
            for row in cur.execute(f"PRAGMA index_list({table})").fetchall():
                first = cur.execute(f"PRAGMA index_info('{row[1]}')").fetchone()
                if first and first[2] == col:
                    return True, [f"✓ The index {row[1]} starts with {col}, so a search on {col} can jump "
                                  f"straight to the matching rows (EXPLAIN QUERY PLAN shows “USING INDEX”)."]
            return False, [f"There's no index starting with {col} on {table} yet.",
                           "The index must be on the orders table and on the order_date column."]
        try:
            got, ncols = _rows(cur, sql)
        except Exception as e:
            return False, [f"SQLite refused it: {e}", "Fix the error first (the hint under the error in Output helps)."]
        finally:
            c.rollback()
        want, wcols = _rows(cur, ex[3])
        return _compare(ex, got, ncols, want, wcols)
    finally:
        c.close()


def _compare(ex, got, ncols, want, wcols):
    fb: list[str] = []
    if ncols != wcols:
        fb.append(f"Your result has {ncols} column(s); this task needs {wcols}. Re-read which columns it asks for.")
        return False, fb
    if len(got) != len(want):
        fb.append(f"Your result has {len(got)} row(s); the right answer has {len(want)}.")
        fb.append("Too many rows usually means a missing filter; too few means a filter that's too strict "
                  "(or a JOIN that drops rows).")
        return False, fb
    if ex[4]:
        if got == want:
            return True, ["✓ Correct — right rows, right order."]
        if sorted(map(repr, got)) == sorted(map(repr, want)):
            return False, ["The rows are right, but the order isn't. Check the sort column and direction."]
    else:
        if sorted(map(repr, got)) == sorted(map(repr, want)):
            return True, ["✓ Correct!"]
    for i, (g, w) in enumerate(zip(sorted(got, key=repr), sorted(want, key=repr))):
        if g != w:
            fb.append(f"Same number of rows, but the values differ (for example a row with {g!r}).")
            break
    fb.append("Check the filter values, and that each column is the one the task asks for, in that order.")
    return False, fb


# ---- the panel beside the editor ----

class PracticePanel(Vertical):
    """Exercise list + task + Check, docked next to the editor."""

    def compose(self) -> ComposeResult:
        with Horizontal(id="pr-head"):
            yield Static(Text("🎓 Practice", style="bold"), id="pr-title")
            yield Static("", id="pr-score")
            yield Button("✕", id="pr-close", compact=True, tooltip=keys("Close practice (⌥P)"))
        yield OptionList(id="pr-list")
        with VerticalScroll(id="pr-body"):
            yield Static(id="pr-task")
            yield Static(id="pr-feedback")
        with Horizontal(id="pr-bar"):
            yield Button("✔ Check  F2", id="pr-check", compact=True, classes="primary")
            yield Button("💡 Hint", id="pr-hint", compact=True)
            yield Button("Next ›", id="pr-next", compact=True)
            yield Button("↺ Reset lab", id="pr-reset", compact=True, tooltip="Rebuild the practice database")

    def on_mount(self) -> None:
        self.current = None
        self.hints_shown = 0
        self.fill()

    def progress(self) -> dict:
        return prefs.get("practice", {}) or {}

    def fill(self) -> None:
        done = self.progress()
        ol = self.query_one("#pr-list", OptionList)
        keep = ol.highlighted
        ol.clear_options()
        topic = None
        for ex in EXERCISES:
            if ex[1] != topic:
                topic = ex[1]
                ol.add_option(Option(Text(f"── {topic}", style=f"bold {design.MUTED}"), disabled=True))
            mark = ("✓ ", design.GREEN) if done.get(ex[0], {}).get("done") else ("○ ", design.MUTED)
            label = Text.assemble(mark, ex[2], no_wrap=True, overflow="ellipsis")
            label.truncate(46, overflow="ellipsis")
            ol.add_option(Option(label, id=ex[0]))
        n = sum(1 for e in EXERCISES if done.get(e[0], {}).get("done"))
        self.query_one("#pr-score", Static).update(Text(f"{n}/{len(EXERCISES)} done", style=design.GREEN))
        if keep is not None:
            ol.highlighted = keep
        elif self.current is None:
            first = next((e[0] for e in EXERCISES if not done.get(e[0], {}).get("done")), EXERCISES[0][0])
            self.select(first)

    def select(self, ex_id: str) -> None:
        self.current, self.hints_shown = ex_id, 0
        ex = BY_ID[ex_id]
        ol = self.query_one("#pr-list", OptionList)
        try:
            ol.highlighted = ol.get_option_index(ex_id)
        except Exception:
            pass
        n = [e[0] for e in EXERCISES].index(ex_id) + 1
        self.query_one("#pr-task", Static).update(Text.assemble(
            (f"Exercise {n} · {ex[1]}\n", f"bold {design.ORANGE}"), (ex[2] + "\n\n", "bold"),
            ("Tables: customers(id, name, city, joined) · products(id, name, category, price) · "
             "orders(id, customer_id, order_date) · order_items(order_id, product_id, qty)\n", design.MUTED),
            ("Write the query in the editor, put the cursor in it, then ✔ Check (F2).", design.MUTED)))
        self.query_one("#pr-feedback", Static).update("")

    @on(OptionList.OptionSelected, "#pr-list")
    @on(OptionList.OptionHighlighted, "#pr-list")
    def picked(self, event) -> None:
        if event.option.id and event.option.id != self.current:
            self.select(event.option.id)

    @on(Button.Pressed, "#pr-hint")
    def hint(self) -> None:
        if not self.current:
            return
        hints = BY_ID[self.current][5]
        self.hints_shown = min(self.hints_shown + 1, len(hints))
        self.query_one("#pr-feedback", Static).update(Text(
            "\n".join(f"💡 {h}" for h in hints[:self.hints_shown]) +
            ("" if self.hints_shown < len(hints) else "\n(no more hints)"), style=design.YELLOW))

    @on(Button.Pressed, "#pr-next")
    def next(self) -> None:
        ids = [e[0] for e in EXERCISES]
        done = self.progress()
        i = ids.index(self.current) if self.current in ids else -1
        later = [x for x in ids[i + 1:] + ids[:i + 1] if not done.get(x, {}).get("done")]
        self.select(later[0] if later else ids[(i + 1) % len(ids)])

    @on(Button.Pressed, "#pr-close")
    def close(self) -> None:
        self.app.action_practice()

    @on(Button.Pressed, "#pr-reset")
    def reset(self) -> None:
        self.query_one("#pr-feedback", Static).update(Text("⏳ Rebuilding the lab…", style=design.MUTED))
        self.run_reset()

    @work(thread=True, exclusive=True, group="practice")
    def run_reset(self) -> None:
        try:
            reset_lab()
            msg = Text("✓ The lab database is fresh again.", style=design.GREEN)
        except Exception as e:
            msg = Text(f"✗ {e}", style="bold red")
        self.app.call_from_thread(self.query_one("#pr-feedback", Static).update, msg)
        self.app.call_from_thread(self.app.refresh_db_tree)

    @on(Button.Pressed, "#pr-check")
    def check_now(self) -> None:
        if not self.current:
            return
        app = self.app
        if not app.current:
            self.query_one("#pr-feedback", Static).update(Text(keys("Open a file first (⌥N)."), style=design.YELLOW))
            return
        sel = app.editor.selected_text
        sql = sel if sel.strip() else et.statement_at(app.editor.text, app.cursor_offset())
        self.query_one("#pr-feedback", Static).update(Text("⏳ Checking…", style=design.MUTED))
        self.run_check(self.current, sql or "")

    @work(thread=True, exclusive=True, group="practice")
    def run_check(self, ex_id: str, sql: str) -> None:
        try:
            ok, lines = check(ex_id, sql)
        except Exception as e:
            ok, lines = False, [f"Couldn't check: {e}"]
        rec = self.progress().setdefault(ex_id, {"done": False, "tries": 0})
        rec["tries"] = rec.get("tries", 0) + 1
        rec["done"] = rec.get("done") or ok
        prefs.load()["practice"][ex_id] = rec
        prefs.save()
        text = Text("\n".join(lines), style=f"bold {design.GREEN}" if ok else design.CORAL)
        if ok:
            text.append("\n\nPress Next › for the next exercise.", style=design.MUTED)
        self.app.call_from_thread(self.query_one("#pr-feedback", Static).update, text)
        self.app.call_from_thread(self.fill)
