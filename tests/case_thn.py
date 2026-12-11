from common import *
async def go(app, pilot):
    app.action_home(); await pilot.pause(0.8)
    t = app.screen.query_one("#tile-add"); t.scroll_visible(); await pilot.pause(0.3)
    await pilot.click("#tile-add"); await pilot.pause(0.6)
    print("FAILS", [] if type(app.screen).__name__=="ConnectionsScreen" else [type(app.screen).__name__])
asyncio.run(start(go, size=(245,62)))
