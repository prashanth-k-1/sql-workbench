from common import *
async def go(app, pilot):
    ed = app.editor
    ed.load_text("SELECT c.name, o.amount FROM customers c JOIN orders o ON o.customer_id = c.id WHERE c.city = 'Hyd' ORDER BY o.amount;")
    ed.move_cursor((0, 3)); await pilot.press("alt+e"); await pilot.pause(1.5)
    pane = app.query_one("#explain-pane")
    print("\n".join(str(w.render()) for w in pane.query("Static"))[:1800])
    shot(app, "3-explain")
    pane.query_one("#x-analyze").press(); await pilot.pause(1.5)
    print("analyze shown:", any("actual time" in str(w.render()) for w in app.query_one("#explain-pane").query("Static")))
    ed.load_text("CREATE TABLE x(a int);"); await pilot.press("alt+e"); await pilot.pause(0.5)
asyncio.run(start(go))
