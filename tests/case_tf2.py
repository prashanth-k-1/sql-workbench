from common import *
import practice, prefs
fails=[]
async def go(app, pilot):
    app.action_practice(); await pilot.pause(3)
    p = app.query_one("#practice"); print("panel shown:", p.display, "db:", app.db, "file:", app.current.name if app.current else None)
    if not p.display or app.db != practice.LAB: fails.append("open")
    shot(app, "PRACTICE")
    async def answer(ex, sql):
        p.select(ex); app.editor.text = sql + "\n"; app.editor.move_cursor((0, 2))
        app.action_practice_check(); await pilot.pause(1.2)
        return str(p.query_one("#pr-feedback").render())
    r = await answer("b3", "SELECT * FROM customers"); print("b3 wrong:", r.replace("\n"," | ")[:150]); fails.extend([] if "row(s)" in r else ["b3 wrong fb"])
    r = await answer("b3", "SELECT * FROM customers WHERE city='Hyderabad'"); print("b3 right:", r[:40]); fails.extend([] if "Correct" in r else ["b3 right"])
    r = await answer("b5", "SELECT name, price FROM products ORDER BY price"); print("b5 order:", r[:80]); fails.extend([] if "order" in r else ["b5 order fb"])
    r = await answer("b2", "SELECT name FROM customers"); print("b2 cols:", r[:80])
    r = await answer("j3", "SELECT c.name, COUNT(o.id) FROM customers c LEFT JOIN orders o ON o.customer_id=c.id GROUP BY c.name"); print("j3:", r[:30]); fails.extend([] if "Correct" in r else ["j3"])
    r = await answer("a2", "SELECT ROUND(AVG(price),2) FROM products"); print("a2:", r[:30]); fails.extend([] if "Correct" in r else ["a2"])
    r = await answer("i1", "CREATE INDEX idx_date ON orders(order_date)"); print("i1:", r[:60]); fails.extend([] if "✓" in r else ["i1"])
    p.query_one("#pr-hint").press(); await pilot.pause(0.3); print("hint:", str(p.query_one("#pr-feedback").render())[:80])
    print("score:", str(p.query_one("#pr-score").render()))
    shot(app, "PRACTICE2")
    print("FAILS", fails)
asyncio.run(start(go, size=(170,48)))
