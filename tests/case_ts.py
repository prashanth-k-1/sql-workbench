from common import *
async def go(app, pilot):
    fails=[]
    await pilot.press("f6"); await pilot.pause(0.3)
    print("screen", type(app.screen).__name__)
    if type(app.screen).__name__!="SearchScreen": fails.append("f6")
    await pilot.press(*"cust"); await pilot.pause(1.0)
    ol = app.screen.query_one("#s-list")
    print("hits", ol.option_count, str(app.screen.query_one("#s-count").render()))
    if ol.option_count < 2: fails.append("few hits")
    shot(app,"S1")
    await pilot.press("enter"); await pilot.pause(1.0)
    print("active", app.query_one("#work").active)
    from workbench import pane_id
    # the first hit is a customers table: zz_feat's, or the practice lab's when an earlier case built it
    if app.query_one("#work").active not in (pane_id("t", "zz_feat", "customers"),
                                             pane_id("t", "sql_practice_lab", "customers")): fails.append("open table")
    from workbench import ServerPane
    await app._open_pane(ServerPane()); await pilot.pause(1.5)
    txt = app.query_one("#srv-info").render()
    shot(app,"S2")
    print("FAILS", fails)
asyncio.run(start(go, size=(180,55)))
