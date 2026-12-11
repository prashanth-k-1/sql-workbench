from common import *
import replication as R
RAN=[]
R.db.query = (lambda orig: (lambda sql, *a, **k: RAN.append(sql) or ([],[]) if sql.split()[0] in ("CREATE","GRANT","CHANGE","START","STOP","RESET") else orig(sql,*a,**k)))(R.db.query)
async def pick(app, pilot, key):
    ol = app.screen.query_one("#pick-list"); ol.highlighted = ol.get_option_index(key); await pilot.press("enter"); await pilot.pause(0.4)
async def go(app, pilot):
    fails=[]
    from workbench import ServerPane
    await app._open_pane(ServerPane()); await pilot.pause(1.2)
    await pilot.click("#m-repl"); await pilot.pause(0.4)
    print("menu", [o.id for o in app.screen.query_one("#pick-list")._options])
    await pick(app, pilot, "explain"); print("explain", type(app.screen).__name__); app.screen.query_one("#yes").press(); await pilot.pause(0.2)
    # source user
    await pilot.click("#m-repl"); await pilot.pause(0.4); await pick(app, pilot, "src_user")
    f = app.screen; print("pw masked:", f.query_one("#f-pw").password)
    f.query_one("#f-pw").value = "S3cret'x"; f.query_one("#ok").press(); await pilot.pause(0.4)
    msg = str(app.screen.query(".msg").first().render()); print("preview:\n", msg)
    if "S3cret" in msg: fails.append("password shown")
    app.screen.query_one("#yes").press(); await pilot.pause(0.3)
    print("ran:", RAN)
    if not RAN or "S3cret\\'x" not in RAN[0]: fails.append("source user sql")
    RAN.clear()
    # replica without GTID and no position -> error, nothing ran
    await pilot.click("#m-repl"); await pilot.pause(0.4); await pick(app, pilot, "make_replica")
    f = app.screen; f.query_one("#f-host").value="10.0.0.5"; f.query_one("#f-pw").value="pw1"; f.query_one("#f-gtid").value="no"
    f.query_one("#ok").press(); await pilot.pause(0.4); print("no-pos screen:", type(app.screen).__name__, "ran", RAN)
    if RAN: fails.append("ran without position")
    # replica with GTID
    await pilot.click("#m-repl"); await pilot.pause(0.4); await pick(app, pilot, "make_replica")
    f = app.screen; f.query_one("#f-host").value="10.0.0.5"; f.query_one("#f-pw").value="pw1"
    f.query_one("#ok").press(); await pilot.pause(0.4)
    print("preview2:\n", str(app.screen.query(".msg").first().render()))
    app.screen.query_one("#no").press(); await pilot.pause(0.3); print("cancel ran:", RAN)
    if RAN: fails.append("cancel ran")
    shot(app,"REP")
    print("FAILS", fails)
asyncio.run(start(go, size=(180,55)))
