from common import *
from results import ResultPane
async def go(app, pilot):
    fails=[]
    app.editor.text = "SELECT id, area FROM docs;\n"; app.action_run(); await pilot.pause(1.3)
    rp = list(app.query(ResultPane))[-1]; print("map button:", bool(rp.query("#r-map")), "geo cols", rp.geo_cols)
    await pilot.click("#r-map"); await pilot.pause(0.4)
    txt = str(rp.query_one("#r-maptext").render()); print("legend lines:", [l for l in txt.splitlines() if l.startswith("■")])
    if len([l for l in txt.splitlines() if l.startswith("■")]) != 1: fails.append("area legend")   # docs has 1 row
    shot(app,"MAP1")
    app.editor.text = "SELECT id, place, area FROM docs;\n"; app.action_run(); await pilot.pause(1.3)
    rp = list(app.query(ResultPane))[-1]; await pilot.click("#r-map"); await pilot.pause(0.4)
    txt = str(rp.query_one("#r-maptext").render()); print("two cols legend:", [l for l in txt.splitlines() if l.startswith("■")])
    if len([l for l in txt.splitlines() if l.startswith("■")]) != 2: fails.append("multi legend")  # 1 row × 2 columns
    app.editor.text = "SELECT id, name FROM customers;\n"; app.action_run(); await pilot.pause(1.2)
    rp = list(app.query(ResultPane))[-1]; print("no geo -> map button:", bool(rp.query("#r-map")))
    if rp.query("#r-map"): fails.append("map on non-geo")
    print("FAILS", fails)
asyncio.run(start(go, size=(180,55)))
