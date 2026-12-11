"""Course, interview, streak, tutor key screen, 'what does this query do?' and charts."""
from common import *
import datetime as dt
import practice, course, interview, explain_query, chart, ai_tutor
fails = []
INDEX_SQL = "CREATE INDEX idx_d ON orders(order_date)"


def all_answers(where):
    for ex in practice.EXERCISES + interview.QUESTIONS:
        sql = INDEX_SQL if ex[3].startswith("INDEX:") else ex[3]
        ok, fb = practice.check(ex[0], sql)
        if not ok:
            fails.append(f"{where}:{ex[0]}"); print("FAIL", where, ex[0], fb)


async def go(app, pilot):
    # every lesson exercise belongs to a real exercise, and every exercise to a lesson
    missing = [e for e in course.COURSE_IDS if e not in practice.BY_ID]
    unused = [e[0] for e in practice.EXERCISES if e[0] not in course.COURSE_IDS]
    print("course ids missing:", missing, "exercises outside the course:", unused)
    if missing or unused: fails.append("course ids")

    # streak arithmetic
    prefs.set("streak", {})
    d = dt.date(2026, 3, 1)
    course.record_success(d); course.record_success(d); course.record_success(d + dt.timedelta(days=1))
    s = course.record_success(d + dt.timedelta(days=2)); print("streak 3 days:", s["count"], s["best"])
    s = course.record_success(d + dt.timedelta(days=5)); print("after a gap:", s["count"], "best", s["best"])
    if (s["count"], s["best"]) != (1, 3): fails.append("streak")
    if course.streak_now(d + dt.timedelta(days=7)) != 0: fails.append("streak_now")
    prefs.set("streak", {})

    # the panel on MySQL (the lab is built fresh with the interview tables)
    app.action_practice(); await pilot.pause(3)
    p = app.query_one("#practice")
    if not p.display or app.db != practice.LAB: fails.append("open")
    all_answers("mysql")
    p.select("b3"); app.editor.text = "SELECT * FROM customers WHERE city='Hyderabad';\n"; app.editor.move_cursor((0, 3))
    app.action_practice_check(); await pilot.pause(1.5)
    fb = str(p.query_one("#pr-feedback").render()); print("course check:", fb.replace("\n", " | ")[:120])
    if "Correct" not in fb or "Streak" not in fb: fails.append("course check")
    shot(app, "COURSE")

    p.query_one("#pr-lesson").press(); await pilot.pause(0.6)
    print("lesson screen:", type(app.screen).__name__)
    if type(app.screen).__name__ != "LessonScreen": fails.append("lesson")
    shot(app, "LESSON")
    app.screen.query_one("#ls-start").press(); await pilot.pause(0.4)
    print("after start, current:", p.current)

    p.query_one("#pr-m-interview").press(); await pilot.pause(0.5)
    print("interview mode:", p.mode, p.current, str(p.query_one("#pr-timer").render()))
    if p.mode != "interview" or p.current not in interview.IDS: fails.append("interview mode")
    p.select("q1"); app.editor.text = "SELECT MAX(salary) FROM employees;\n"; app.editor.move_cursor((0, 3))
    app.action_practice_check(); await pilot.pause(1.5)
    fb = str(p.query_one("#pr-feedback").render()); print("q1 wrong:", fb[:80])
    if "Correct" in fb: fails.append("q1 wrong passed")
    app.editor.text = "SELECT salary FROM employees ORDER BY salary DESC LIMIT 1 OFFSET 1;\n"; app.editor.move_cursor((0, 3))
    app.action_practice_check(); await pilot.pause(1.5)
    fb = str(p.query_one("#pr-feedback").render()); print("q1 right:", fb.replace("\n", " | ")[:120])
    if "Solved in" not in fb or "q1" not in interview.times(): fails.append("q1 time")
    shot(app, "INTERVIEW")
    p.query_one("#pr-progress").press(); await pilot.pause(0.6)
    print("progress screen:", type(app.screen).__name__)
    if type(app.screen).__name__ != "ProgressScreen": fails.append("progress")
    shot(app, "PROGRESS")
    app.screen.dismiss(None); await pilot.pause(0.3)
    p.query_one("#pr-m-course").press(); await pilot.pause(0.3)

    # what does this query do?
    app.editor.text = ("SELECT c.name, COUNT(o.id) AS n FROM customers c LEFT JOIN orders o ON o.customer_id = c.id "
                       "GROUP BY c.id, c.name HAVING COUNT(o.id) > 1 ORDER BY n DESC LIMIT 3;\n")
    app.editor.move_cursor((0, 5)); app.action_explain_query(); await pilot.pause(0.6)
    print("explain screen:", type(app.screen).__name__)
    if type(app.screen).__name__ != "ExplainQueryScreen": fails.append("explain screen")
    shot(app, "EXPLAINQ")
    app.screen.dismiss(None); await pilot.pause(0.3)
    steps = explain_query.explain("UPDATE products SET price = 1")
    print("no-WHERE warning:", steps[-1][:50])
    if "EVERY row" not in steps[-1]: fails.append("update warn")

    # chart view
    app.editor.text = "SELECT category, COUNT(*) AS products, AVG(price) AS avg_price FROM products GROUP BY category;\n"
    app.editor.move_cursor((0, 3)); app.action_run(); await pilot.pause(1.5)
    rp = app.query("ResultPane").last()
    rp.query_one("#r-chart").press(); await pilot.pause(0.5)
    txt = str(rp.query_one("#r-charttext").render()); print("chart:", txt.splitlines()[0] if txt else "")
    if "█" not in txt: fails.append("bars")
    shot(app, "CHART")
    rp.query_one("#rc-line").press(); await pilot.pause(0.3)
    rp.query_one("#rc-col").press(); await pilot.pause(0.3)
    txt = str(rp.query_one("#r-charttext").render())
    if "●" not in txt: fails.append("line")
    shot(app, "CHARTLINE")

    # tutor: without a key it asks for one; replies never contain written-out SQL
    ai_tutor.get_key = lambda: None
    app.action_tutor(); await pilot.pause(0.5)
    t = app.screen; print("tutor:", type(t).__name__)
    t.query_one("#tu-q").value = "why is this wrong?"; t.send(); await pilot.pause(0.5)
    print("asks for key:", type(app.screen).__name__)
    if type(app.screen).__name__ != "KeyScreen": fails.append("key screen")
    shot(app, "TUTORKEY")
    await pilot.press("escape"); await pilot.pause(0.3); await pilot.press("escape"); await pilot.pause(0.3)
    print("back to:", type(app.screen).__name__)
    if "SELECT" in ai_tutor.scrub("Try: SELECT name FROM customers WHERE city IS NULL ORDER BY name"):
        fails.append("scrub")

    # the same answers on the SQLite lab
    practice.LAB_FILE = S/"lab.sqlite"; practice.LAB_FILE.unlink(missing_ok=True)
    lite = cx.new_profile("lite"); lite.update(engine="sqlite", file=str(S/"x.sqlite"), schema=str(S/"x.sqlite"))
    app.switch_connection(lite, ""); await pilot.pause(1)
    app.query_one("#practice").display = False
    app.action_practice(); await pilot.pause(2.5)
    all_answers("sqlite")
    print("FAILS", fails)
asyncio.run(start(go, size=(170, 48)))
