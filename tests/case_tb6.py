from common import *
async def more(app, pilot, key):
    app.action_more(); await pilot.pause(0.3)
    ol = app.screen.query_one("#pick-list"); ol.highlighted = ol.get_option_index(key); await pilot.press("enter"); await pilot.pause(0.4)
async def go(app, pilot):
    app.editor.text = "SELECT  id,\tname\nFROM customers;\n"; app.editor.focus(); await pilot.pause(0.3)
    await more(app, pilot, "hidden")
    lines = [app.editor.render_line(i).text for i in range(3)]
    print([l.rstrip() for l in lines])
    app.editor.move_cursor((1,4)); await pilot.press("x"); await pilot.pause(0.2)
    print("typed ok:", app.editor.text.splitlines()[1])
    shot(app,"HID")
    await more(app, pilot, "hidden"); print("off:", app.editor.render_line(0).text.rstrip())
    ok = "SELECT··id," in lines[0] and lines[0].rstrip().endswith("¶") and lines[1].rstrip().endswith("customers;¶") and "·" not in app.editor.render_line(0).text
    print("FAILS", [] if ok and app.editor.text.splitlines()[1]=="FROMx customers;" else ["hidden"])
asyncio.run(start(go))
