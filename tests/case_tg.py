from common import *
from editor_tools import ResultPane
SQL = """SELECT id, name, city, UPPER(city) AS up FROM customers;
SELECT c.name, o.amount FROM customers c JOIN orders o ON o.customer_id=c.id;
SELECT name FROM customers;
SELECT * FROM big_orders;
SELECT a.id, b.name FROM customers a JOIN customers b ON a.id = b.id;
"""
async def go(app, pilot):
    await pilot.press("alt+r"); await pilot.pause(1.5)
    panes = list(app.query(ResultPane))
    for p in panes: print(p.id, "edit:", bool(p.edit), "|", p.why)
    p = panes[0]; app.query_one("#results").active = p.id; await pilot.pause(0.3)
    g = p.query_one("DataTable")
    g.move_cursor(row=0, column=1); g.focus(); await pilot.press("enter"); await pilot.pause(0.3)
    app.screen.query_one("Input").value = "Ravi K"; app.screen.query_one("#ok" if app.screen.query("#ok") else "Button").press(); await pilot.pause(0.3)
    g.move_cursor(row=1, column=2); p.query_one("#r-edit").press(); await pilot.pause(0.3)
    cb = app.screen.query("Checkbox"); cb.first().value = True; app.screen.query("Button").first().press(); await pilot.pause(0.3)
    g.move_cursor(row=3, column=0); p.query_one("#r-del").press(); await pilot.pause(0.2)
    g.move_cursor(row=0, column=3); p.query_one("#r-edit").press(); await pilot.pause(0.2)
    print("calc col screen:", type(app.screen).__name__)
    p.query_one("#r-add").press(); await pilot.pause(0.3)
    ins = list(app.screen.query("Input")); print("add fields:", [i.id for i in ins])
    ins[1].value = "Zed"; ins[2].value = "goa"; app.screen.query("Button").first().press(); await pilot.pause(0.3)
    print("apply label:", p.query_one("#r-apply").label)
    shot(app, "g1")
    for s in p.statements(): print("  ", s[2])
    p.query_one("#r-apply").press(); await pilot.pause(0.3); app.screen.query_one("#yes").press(); await pilot.pause(0.5)
    print("db now:", dbx.query("SELECT id,name,city FROM zz_feat.customers ORDER BY id")[1])
    # failure: delete customer 1 (has orders, FK) -> rollback all
    g.move_cursor(row=0, column=1); await pilot.press("enter"); await pilot.pause(0.2)
    app.screen.query_one("Input").value = "SHOULD NOT SAVE"; app.screen.query("Button").first().press(); await pilot.pause(0.2)
    g.move_cursor(row=0, column=0); p.query_one("#r-del").press(); g.move_cursor(row=0,column=0); p.query_one("#r-del").press()
    g.move_cursor(row=1, column=0); p.query_one("#r-del").press(); await pilot.pause(0.2)
    print("pending:", [s[2] for s in p.statements()])
    p.query_one("#r-apply").press(); await pilot.pause(0.3); app.screen.query_one("#yes").press(); await pilot.pause(0.5)
    print("after failed apply:", dbx.query("SELECT id,name FROM zz_feat.customers ORDER BY id")[1], "| pending kept:", len(p.statements()))
asyncio.run(start(go, size=(170, 50), body=SQL))
