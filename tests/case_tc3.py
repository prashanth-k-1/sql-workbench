from common import *
from workbench import ERPane
import os
OUT = os.path.abspath("erout")
async def go(app, pilot):
    fails=[]
    await app._open_pane(ERPane("zz_feat")); await pilot.pause(1.0)
    for fmt, n in (("png",1),("pdf",2),("svg",3),("sql",0)):
        app.finder = lambda kind, cb, *a, **k: app.call_later(cb, f"{OUT}/diag")
        await pilot.click("#er-export"); await pilot.pause(0.4)
        lst = app.screen.query_one("#pick-list")
        keys=[o.id for o in lst._options]; lst.highlighted = keys.index(fmt); lst.action_select(); await pilot.pause(1.5)
    print(sorted(os.listdir(OUT)))
    for f in ("diag.png","diag.pdf","diag.svg","diag.sql"):
        if not os.path.exists(f"{OUT}/{f}") or os.path.getsize(f"{OUT}/{f}")<100: fails.append(f)
    print("FAILS", fails)
asyncio.run(start(go, size=(180,50)))
