from common import *
async def go(app, pilot):
    ed = app.editor
    ed.load_text(""); ed.focus()
    await pilot.press(*"SELECT c.na"); await pilot.pause(0.2)
    comp = app.query_one("#completer")
    print("no alias yet ->", comp.display, [comp.get_option_at_index(i).id for i in range(comp.option_count)] if comp.display else "")
    ed.load_text(""); await pilot.press(*"SELECT * FROM customers c WHERE c.ci"); await pilot.pause(0.2)
    print("alias c. ->", comp.display, comp.choice)
    await pilot.press("tab"); await pilot.pause(0.1)
    print("after tab:", repr(ed.text))
    ed.load_text(""); ed.move_cursor((0,0)); await pilot.press(*"SELECT * FROM ord"); await pilot.pause(0.2)
    print("table ord ->", comp.choice); shot(app, "1-complete")
    await pilot.press("enter"); print("after enter:", repr(ed.text))
    await pilot.press(*" gro"); await pilot.pause(0.1); print("keyword gro ->", comp.choice)
    await pilot.press("escape"); print("escape hides:", not comp.display)
    # run a script with 2 results, an error, a DML
    ed.load_text("SELECT * FROM customers;\nSELECT c.name, SUM(o.amount) total FROM customers c JOIN orders o ON o.customer_id=c.id GROUP BY c.name;\nSELECT nope FROM customers;\nUPDATE customers SET city='Hyd' WHERE id=2;\nSELECT 1/0;")
    await pilot.press("alt+r"); await pilot.pause(2)
    print("\n".join(outtext(app)))
    res = app.query_one("#results", TabbedContent)
    print("tabs:", [p.id for p in res.query("TabPane")], "active:", res.active)
    res.active = "result-2"; await pilot.pause(0.3)
    g = app.query_one("#result-2 DataTable", DataTable); print("result-2 rows:", g.row_count, "cols:", [str(c.label) for c in g.columns.values()])
    shot(app, "2-results")
    # statement at cursor
    ed.move_cursor((0, 5)); await pilot.press("alt+enter"); await pilot.pause(1.5)
    print("stmt run:", [l for l in outtext(app) if l.startswith("›")])
    # stop
    ed.load_text("SELECT SLEEP(20);\nSELECT 'should not run';"); await pilot.press("alt+r"); await pilot.pause(1)
    print("stop enabled:", not app.query_one("#b-stop").disabled)
    app.query_one("#b-stop").press(); await pilot.pause(2)
    print("after stop:", [l for l in outtext(app) if l.strip()][1:])
    # format
    ed.load_text("select name,city from customers where city='Hyd' order by name"); await pilot.press("alt+f"); await pilot.pause(0.2)
    print("formatted:\n" + ed.text)
    # USE switches db
    ed.load_text("USE practice; SELECT DATABASE();"); await pilot.press("alt+r"); await pilot.pause(1.5)
    print("db after USE:", app.db)
    print("history lines:", len(et.load_history()))
asyncio.run(start(go))
