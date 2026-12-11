from common import *
from er_canvas import ERCanvas
import er_canvas
er_canvas.LAYOUT_FILE = S/"er_layout.json"
(S/"er_layout.json").unlink(missing_ok=True)
async def go(app, pilot):
    fails=[]
    from workbench import ERPane
    await app._open_pane(ERPane("zz_feat")); await pilot.pause(1.0)
    cv = app.query_one(ERCanvas)
    print({n:(b.x,b.y,b.w,b.height) for n,b in cv.boxes.items()})
    shot(app,"E1")
    b = cv.boxes["orders"]; x0,y0 = b.x, b.y
    await pilot.mouse_down(cv, offset=(b.x+3, b.y)); await pilot.pause(0.1)
    await pilot.hover(cv, offset=(x0+13, y0+12)); await pilot.pause(0.1)
    await pilot.mouse_up(cv, offset=(x0+13, y0+12)); await pilot.pause(0.3)
    b = cv.boxes["orders"]; print("moved to", b.x, b.y, "from", x0, y0)
    if (b.x,b.y)==(x0,y0): fails.append("drag did nothing")
    saved = er_canvas.load_layout(cv.key); print("saved", saved.get("orders"))
    if saved.get("orders") != [b.x,b.y]: fails.append("not saved")
    cv.focus(); await pilot.press("tab"); await pilot.press("right","right"); await pilot.pause(0.2)
    print("selected", cv.selected)
    shot(app,"E2")
    await pilot.click("#er-auto"); await pilot.pause(0.3)
    print("after auto", cv.boxes["orders"].x, cv.boxes["orders"].y)
    print("FAILS", fails)
asyncio.run(start(go, size=(170,50)))
