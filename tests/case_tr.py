from common import *
from results import ResultPane, ValueScreen, export_text, RGrid
import json
async def go(app, pilot):
    fails=[]
    app.editor.text = "SELECT id, info, place, area, raw FROM docs ORDER BY id;\n"
    app.action_run(); await pilot.pause(1.5)
    rp = app.query_one(ResultPane)
    print("edit", bool(rp.edit), "stats", rp.stats and rp.stats["rows_examined"])
    shot(app, "R1")
    # value viewer JSON
    rp.grid.move_cursor(row=0, column=1); rp.open_value(); await pilot.pause(0.6)
    vs = app.screen; print("viewer kind", vs.kind())
    if vs.kind()!="JSON": fails.append("json kind")
    await pilot.click("#vv-tree"); await pilot.pause(0.3); shot(app,"R2")
    # edit json and keep
    vs.query_one("#vv-text").text = '{"x": 2}'
    await pilot.click("#vv-ok"); await pilot.pause(0.3)
    print("changes", rp.changes)
    if rp.changes.get((0,1)) != '{"x": 2}': fails.append("json edit")
    # spatial
    rp.grid.move_cursor(row=0, column=3); rp.open_value(); await pilot.pause(0.6)
    print("viewer kind", app.screen.kind()); shot(app,"R3")
    if app.screen.kind()!="spatial": fails.append("spatial kind")
    await pilot.press("escape"); await pilot.pause(0.2)
    # cell menu via key M on name
    rp.grid.move_cursor(row=0, column=0); rp.grid.focus(); await pilot.press("m"); await pilot.pause(0.4)
    print("menu", type(app.screen).__name__)
    if type(app.screen).__name__ != "PickScreen": fails.append("cell menu")
    await pilot.press("escape")
    # form view
    await pilot.click("#r-form"); await pilot.pause(0.4)
    print("form pos", str(rp.query_one("#rf-pos").render()))
    await pilot.press("right"); await pilot.pause(0.2)
    print("form pos2", str(rp.query_one("#rf-pos").render()))
    shot(app,"R4")
    await pilot.click("#r-stats"); await pilot.pause(0.3); shot(app,"R5")
    rp.discard()
    # exports
    rows=[[1,'a "q"',None],[2,'b<c>',3.5]]
    for f in ("csv","tsv","json","xml","html","md","sql"):
        out = export_text(f, ["id","name","v"], rows, "t")
        assert out, f
    print(export_text("json", ["id","name","v"], rows, "t")[:80].replace("\n"," "))
    print(export_text("md", ["id","name","v"], rows, "t"))
    # visual explain
    app.editor.text = "SELECT c.name, SUM(o.amount) FROM customers c JOIN orders o ON o.customer_id=c.id GROUP BY c.name;\n"
    app.editor.move_cursor((0,5)); app.action_explain(); await pilot.pause(1.5)
    res = app.query_one("#results"); print("active", res.active)
    shot(app,"R6")
    print("FAILS", fails)
asyncio.run(start(go, size=(200,55)))
