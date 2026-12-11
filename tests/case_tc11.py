from common import *
async def go(app, pilot):
    res = {}
    for sel in ("#b-run", "#b-more", "#editor", "#tree", "#t-conn", "#output"):
        await pilot.hover(sel); await pilot.pause(0.2)
        res[sel] = app.pointer_for(app.mouse_over)
    print(res)
    ok = res["#b-run"] == "pointer" and res["#editor"] == "text" and res["#tree"] == "pointer" and res["#t-conn"] == "pointer"
    print("FAILS", [] if ok else ["pointer map"])
asyncio.run(start(go))
