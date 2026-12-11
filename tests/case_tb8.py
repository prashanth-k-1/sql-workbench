from common import *
from workbench import DbTree
async def go(app, pilot):
    tree = app.query_one(DbTree)
    app.query_one("#db-tab").parent.parent.active = "db-tab"
    await pilot.pause(0.4)
    tree.rebuild("zz_feat"); await pilot.pause(0.3)
    line = next(i for i in range(tree.last_line+1) if (n:=tree.get_node_at_line(i)) and n.data==("db","zz_feat"))
    await pilot.click(tree, offset=(6, line - int(tree.scroll_offset.y)), button=3); await pilot.pause(0.4)
    print("right-click opens:", type(app.screen).__name__, str(app.screen.query("Static").first().render()) if type(app.screen).__name__=="PickScreen" else "")
    print("FAILS", [] if type(app.screen).__name__=="PickScreen" else ["right click"])
asyncio.run(start(go))
