from common import *
import json
from home import HomeScreen, Tile
OUT = S/"exp-conns.json"; OUT.unlink(missing_ok=True)
def fake_finder(app, path):
    app.finder = lambda kind, cb, *a, **k: app.call_later(cb, str(path))
async def go(app, pilot):
    fails=[]
    app.action_home(); await pilot.pause(0.6)
    hs = app.screen; n0 = len(hs.tiles)
    print("tiles", n0)
    # export
    fake_finder(app, S/"exp-conns"); await pilot.click("#h-export"); await pilot.pause(0.5)
    data = json.loads(OUT.read_text()); print("exported", len(data["profiles"]), "has password key:", any("password" in p for p in data["profiles"]))
    if len(data["profiles"]) != n0: fails.append("export count")
    # import (same file -> copies get '(imported)')
    fake_finder(app, OUT); await pilot.click("#h-import"); await pilot.pause(0.6)
    print("after import", len(hs.tiles), [t.profile["name"] for t in hs.tiles])
    if len(hs.tiles) != 2*n0: fails.append("import count")
    # bad import
    (S/"bad.json").write_text("{nope"); fake_finder(app, S/"bad.json"); await pilot.click("#h-import"); await pilot.pause(0.4)
    print("bad import note:", str(hs.query_one("#home-status").render())[:80] if hs.query("#home-status") else "?")
    # delete last imported tile
    hs.tiles[-1].focus(); await pilot.pause(0.1)
    await pilot.click("#h-del"); await pilot.pause(0.4)
    print("confirm", type(app.screen).__name__)
    app.screen.query_one("#yes").press(); await pilot.pause(0.5)
    print("after delete", len(hs.tiles))
    if len(hs.tiles) != 2*n0-1: fails.append("delete")
    # new -> ConnectionsScreen opens with a new profile
    await pilot.click("#h-new"); await pilot.pause(0.6)
    print("new opens", type(app.screen).__name__)
    if type(app.screen).__name__ != "ConnectionsScreen": fails.append("new")
    shot(app, "H-new")
    await pilot.press("escape"); await pilot.pause(0.5)
    print("back on", type(app.screen).__name__)
    shot(app, "H-home")
    print("FAILS", fails)
asyncio.run(start(go, size=(170,50)))
