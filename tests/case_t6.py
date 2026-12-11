from common import *
from textual.widgets import SelectionList
from workbench import TablePane
async def go(app, pilot):
    app.open_table("zz_feat", "customers"); await pilot.pause(0.8)
    tp = app.query_one(TablePane)
    tp.query_one("TabbedContent.inner").active = tp.query_one("TabbedContent.inner").query("TabPane")[2].id; await pilot.pause(0.3)
    print("indexes:", [(i["name"], i["kind"], i["columns"]) for i in tp.ix_list])
    tp.query_one("#ix-add").press(); await pilot.pause(0.4)
    scr = app.screen; sl = scr.query_one(SelectionList); sl.select("city"); await pilot.pause(0.1); sl.select("name"); await pilot.pause(0.2)
    print("index sql:", scr.sql()); shot(app, "6-index")
    scr.query_one("#i-ok").press(); await pilot.pause(0.6)
    print("status:", str(tp.query_one("#status").render())); print("indexes now:", [(i["name"], i["columns"]) for i in tp.ix_list])
    # explain now uses index?
    # drop it
    g = tp.query_one("#ixgrid"); g.move_cursor(row=[i["name"] for i in tp.ix_list].index("idx_customers_city_name"))
    tp.query_one("#ix-drop").press(); await pilot.pause(0.3); app.screen.query_one("#yes").press(); await pilot.pause(0.6)
    print("after drop:", [i["name"] for i in tp.ix_list])
    # FK on orders: add one more table to point to
    dbx.execute("CREATE TABLE IF NOT EXISTS zz_feat.cities(code VARCHAR(30) PRIMARY KEY)")
    dbx.execute("INSERT IGNORE INTO zz_feat.cities VALUES ('Hyd'),('Blr'),('Chn')")
    tp.load(); await pilot.pause(0.3)
    tp.query_one("#fk-add").press(); await pilot.pause(0.4); scr = app.screen
    scr.query_one("#f-col").value = "city"; scr.query_one("#f-table").value = "cities"; await pilot.pause(0.3)
    print("fk sql:", scr.sql()); shot(app, "6-fk")
    scr.query_one("#f-ok").press(); await pilot.pause(0.6)
    print("fks:", tp.fk_list)
    tp.query_one("#fk-drop").press(); await pilot.pause(0.3); app.screen.query_one("#yes").press(); await pilot.pause(0.6)
    print("fks after drop:", tp.fk_list)
    # maintenance
    for op in ("analyze", "optimize", "check", "checksum", "repair"):
        tp.query_one(f"#mt-{op}").press(); await pilot.pause(0.4)
        g = tp.query_one("#m-grid"); print(op, "->", [str(g.get_cell_at((0, c))) for c in range(len(g.columns))][-2:])
    tp.query_one("TabbedContent.inner").active = tp.query_one("TabbedContent.inner").query("TabPane")[3].id; await pilot.pause(0.3)
    print("stats:", str(tp.query_one("#m-stats").render())[:120]); shot(app, "6-maint")
asyncio.run(start(go))
