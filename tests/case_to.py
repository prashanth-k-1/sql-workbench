from common import *
import options
CNF = S/"my-test.cnf"
async def go(app, pilot):
    dbx.ACTIVE["mgmt"]["config_file"] = str(CNF)
    await app._open_pane(options.OptionsPane()); await pilot.pause(0.8); p = app.query_one(options.OptionsPane)
    print("rows:", len(p.rows), "| file note:", str(p.query_one("#op-file").render())[:70])
    def pick(name):
        g = p.query_one("#op-grid"); g.move_cursor(row=[r[0] for r in p.rows].index(name))
    for name in ("bind_address", "max_connections"):
        r = p.rows[[x[0] for x in p.rows].index(name)]; print(f"  {name}: file={r[5]} live={r[6]}")
    # set max_connections 200
    pick("max_connections"); p.query_one("#op-edit").press(); await pilot.pause(0.3)
    scr = app.screen; scr.query_one("#o-on").value = True; scr.query_one("#o-val").value = "200"; scr.query_one("#o-ok").press(); await pilot.pause(1.5)
    # invalid range rejected in form
    pick("max_connections"); p.query_one("#op-edit").press(); await pilot.pause(0.3)
    scr = app.screen; scr.query_one("#o-val").value = "abc"; scr.query_one("#o-ok").press(); await pilot.pause(0.2)
    print("form error:", str(scr.query_one("#o-err").render())); scr.query_one("#o-cancel").press(); await pilot.pause(0.2)
    # bool
    pick("slow_query_log"); p.query_one("#op-edit").press(); await pilot.pause(0.3)
    scr = app.screen; scr.query_one("#o-on").value = True; scr.query_one("#o-val").value = "ON"; scr.query_one("#o-ok").press(); await pilot.pause(1.5)
    # raw edit with a bad option -> refused by mysqld
    before = CNF.read_text()
    p.save(before + "max_connectionz = 5\n", "raw"); await pilot.pause(0.3)
    print("bad raw kept out:", CNF.read_text() == before)
    # disable bind-address -> commented out
    pick("bind_address"); p.query_one("#op-edit").press(); await pilot.pause(0.3)
    scr = app.screen; scr.query_one("#o-on").value = False; scr.query_one("#o-ok").press(); await pilot.pause(1.5)
    print("--- file now:\n" + CNF.read_text())
    print("backups:", [f.name[:22] for f in S.glob("my-test.cnf.bak-*")])
    p.query_one("#op-group").value = "Memory"; await pilot.pause(0.3); print("memory rows:", [r[0] for r in p.rows][:4])
    p.query_one("#op-group").value = "All"; await pilot.pause(0.4); pick("max_connections"); await pilot.pause(0.3)
    shot(app, "o1")
asyncio.run(start(go, size=(170, 50)))
