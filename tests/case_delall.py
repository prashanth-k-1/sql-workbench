from common import *
import json
from home import HomeScreen
from conn_ui import ConnectionsScreen
cx.clear_password = lambda pid: None      # never touch the real Keychain in tests
fails = []
async def go(app, pilot):
    # 1) Home: delete all but 2
    app.action_home(); await pilot.pause(0.8)
    home = app.screen; assert isinstance(home, HomeScreen)
    while len(cx.load()["profiles"]) > 2:
        home.action_delete(); await pilot.pause(0.3)
        await pilot.press("tab"); await pilot.click("#ok") if app.screen.query("#ok") else None
        await pilot.pause(0.4)
        if not isinstance(app.screen, HomeScreen):
            # confirm by dismissing True
            app.screen.dismiss(True); await pilot.pause(0.5)
    print("after home:", len(cx.load()["profiles"]))
    # 2) delete the last ones on Home too, down to 0
    while cx.load()["profiles"]:
        home.action_delete(); await pilot.pause(0.3)
        if not isinstance(app.screen, HomeScreen):
            app.screen.dismiss(True); await pilot.pause(0.5)
    d = cx.load(); print("home zero:", d)
    if d["profiles"]: fails.append("home could not delete all")
    print("status:", str(home.query_one("#home-status").render()))
    shot(app, "DELALL")
    # 3) Connections screen opens with an empty store, then delete that one
    app.push_screen(ConnectionsScreen("x")); await pilot.pause(0.8)
    cs = app.screen; print("form:", cs.prof["name"])
    cs.delete_profile(); await pilot.pause(0.5)
    print("conn screen closed:", not isinstance(app.screen, ConnectionsScreen), cx.load())
asyncio.run(start(go, size=(170, 50)))
print("FAILS", fails)
