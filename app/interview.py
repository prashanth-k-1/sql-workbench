"""Interview practice: the classic SQL interview questions, by level, against a timer.

Each question is checked like a practice exercise (same lab database, same checker). Solving one
records your time; the 📊 Progress page shows your best times. Hints are in words only — the
expected query is never shown.
"""

from __future__ import annotations

from rich.table import Table
from rich.text import Text

import design
import prefs

LEVELS = {"Easy": 5 * 60, "Medium": 10 * 60, "Hard": 15 * 60}     # suggested time per question

# id, level, task, expected (hidden), ordered, hints — the same shape as practice.EXERCISES
QUESTIONS = [
    ("q1", "Easy", "Find the second highest salary (one number).",
     "SELECT MAX(salary) FROM employees WHERE salary < (SELECT MAX(salary) FROM employees)", False,
     ["First think: how do you get the highest salary?",
      "The second highest is the highest of the salaries that are below that one."]),
    ("q2", "Easy", "Find employee names that appear more than once (name and how many times).",
     "SELECT name, COUNT(*) FROM employees GROUP BY name HAVING COUNT(*) > 1", False,
     ["Group the rows by name and count each group.", "Keep only groups whose count is over 1 — that's HAVING."]),
    ("q3", "Easy", "Show the name and salary of employees who earn more than the average salary.",
     "SELECT name, salary FROM employees WHERE salary > (SELECT AVG(salary) FROM employees)", False,
     ["The average needs its own query, in brackets, inside WHERE."]),
    ("q4", "Easy", "Show how many employees work in each department (dept and count).",
     "SELECT dept, COUNT(*) FROM employees GROUP BY dept", False,
     ["One row per department means GROUP BY."]),
    ("q5", "Easy", "Show the highest salary in each department (dept and the salary).",
     "SELECT dept, MAX(salary) FROM employees GROUP BY dept", False,
     ["Group by department and take a total of the salary column."]),
    ("q6", "Medium", "Show the names of employees who earn more than their manager.",
     "SELECT e.name FROM employees e JOIN employees m ON m.id = e.manager_id WHERE e.salary > m.salary", False,
     ["The manager is also a row in employees: join the table to itself (a self join).",
      "Give the table two different aliases, match the employee's manager_id with the manager's id."]),
    ("q7", "Medium", "Show the names of departments that have no employees.",
     "SELECT d.name FROM departments d LEFT JOIN employees e ON e.dept = d.name WHERE e.id IS NULL", False,
     ["Start from departments and keep every one of them, matched or not.",
      "Where nothing matched, the employee columns are NULL."]),
    ("q8", "Medium", "Show the top 3 different salary values, highest first.",
     "SELECT DISTINCT salary FROM employees ORDER BY salary DESC LIMIT 3", True,
     ["Two people can have the same salary — remove repeats first.", "Then sort and keep only 3 rows."]),
    ("q9", "Medium", "Show the ids of customers who ordered in both January 2026 and February 2026 (each id once).",
     "SELECT DISTINCT customer_id FROM orders WHERE order_date BETWEEN '2026-01-01' AND '2026-01-31' "
     "AND customer_id IN (SELECT customer_id FROM orders WHERE order_date BETWEEN '2026-02-01' AND '2026-02-28')",
     False,
     ["Find the January customers; then keep only those that also appear among the February customers.",
      "A sub-query with IN works; so does joining orders to itself."]),
    ("q10", "Medium", "Find the third highest different salary (one number), without LIMIT/OFFSET.",
     "SELECT DISTINCT salary FROM employees e1 WHERE 2 = "
     "(SELECT COUNT(DISTINCT salary) FROM employees e2 WHERE e2.salary > e1.salary)", False,
     ["For a salary to be third highest, exactly two different salaries must be bigger than it.",
      "A correlated sub-query can count, for each salary, how many different salaries are above it."]),
    ("q11", "Hard", "For each order (id, order_date) show its number of items and a running total of items "
                    "across orders by date, earliest first.",
     "WITH t AS (SELECT o.id, o.order_date, SUM(i.qty) AS items FROM orders o JOIN order_items i "
     "ON i.order_id = o.id GROUP BY o.id, o.order_date) "
     "SELECT id, order_date, items, SUM(items) OVER (ORDER BY order_date) FROM t ORDER BY order_date", True,
     ["First get one row per order with its total quantity (a join and GROUP BY — a WITH block keeps it tidy).",
      "A running total is a window function: SUM(…) OVER (ORDER BY …)."]),
    ("q12", "Hard", "Rank employees by salary inside their department (dept, name, salary, rank; ties share a rank).",
     "SELECT dept, name, salary, RANK() OVER (PARTITION BY dept ORDER BY salary DESC) FROM employees", False,
     ["Ranking is a window function.", "PARTITION BY restarts the ranking for each department."]),
    ("q13", "Hard", "Show the top 2 earners of every department (dept, name, salary); ties both count.",
     "WITH r AS (SELECT dept, name, salary, DENSE_RANK() OVER (PARTITION BY dept ORDER BY salary DESC) AS rk "
     "FROM employees) SELECT dept, name, salary FROM r WHERE rk <= 2", False,
     ["Rank inside each department first (a window function).",
      "You can't filter a window function in the same WHERE — rank in a WITH block, then filter it."]),
    ("q14", "Hard", "Orders per month (month as 'YYYY-MM', count) and the change from the previous month, "
                    "oldest month first.",
     "WITH m AS (SELECT SUBSTR(order_date, 1, 7) AS month, COUNT(*) AS n FROM orders "
     "GROUP BY SUBSTR(order_date, 1, 7)) SELECT month, n, n - LAG(n) OVER (ORDER BY month) FROM m ORDER BY month",
     True,
     ["The first 7 characters of a date are its 'YYYY-MM' — SUBSTR can cut them.",
      "The previous row's value comes from LAG(…) OVER (ORDER BY …); the first month has no previous one."]),
    ("q15", "Hard", "Show the names of employees hired in the same year as their manager.",
     "SELECT e.name FROM employees e JOIN employees m ON m.id = e.manager_id "
     "WHERE SUBSTR(e.hired, 1, 4) = SUBSTR(m.hired, 1, 4)", False,
     ["Join employees to itself to reach each manager.", "Compare the year part of the two hire dates."]),
]
IDS = [q[0] for q in QUESTIONS]

TABLES_NOTE = ("Tables: employees(id, name, dept, salary, manager_id, hired) · departments(name, city) · "
               "customers(id, name, city, joined) · products(id, name, category, price) · "
               "orders(id, customer_id, order_date) · order_items(order_id, product_id, qty)")


def times() -> dict:
    return prefs.get("interview", {}) or {}


def record(qid: str, seconds: float) -> bool:
    """Save a solve time; True when it's a new best."""
    t = dict(times())
    rec = dict(t.get(qid) or {})
    best = rec.get("best")
    new_best = best is None or seconds < best
    if new_best:
        rec["best"] = round(seconds)
    rec["solved"] = rec.get("solved", 0) + 1
    t[qid] = rec
    prefs.set("interview", t)
    return new_best


def clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}"


def progress_table() -> Table:
    t = Table.grid(padding=(0, 2))
    t.add_column(width=3)
    t.add_column()
    t.add_column(justify="right")
    tm = times()
    t.add_row("", Text("Interview questions", style=f"bold {design.BLUE}"), Text("best time", style=design.MUTED))
    for level in LEVELS:
        qs = [q for q in QUESTIONS if q[1] == level]
        n = sum(1 for q in qs if q[0] in tm)
        t.add_row("", Text(f"{level} — {n}/{len(qs)} solved", style="bold"), "")
        for q in qs:
            rec = tm.get(q[0])
            t.add_row(Text("✓" if rec else "○", style=design.GREEN if rec else design.MUTED),
                      Text(q[2][:70] + ("…" if len(q[2]) > 70 else "")),
                      Text(clock(rec["best"]) if rec else "—", style=design.MUTED))
    return t
