from common import *
from textual.widgets import OptionList
async def go(app, pilot):
    ed = app.editor
    ed.load_text("SELECT name FROM customers;\nSELECT COUNT(*) FROM orders;\nSELECT bad FROM orders;")
    await pilot.press("alt+r"); await pilot.pause(1.5)
    ed.load_text("-- new\n"); ed.move_cursor((1,0))
    await pilot.press("alt+h"); await pilot.pause(0.5)
    scr = app.screen; print("screen:", type(scr).__name__, "history items:", scr.query_one("#h-list").option_count)
    await pilot.press(*"count"); await pilot.pause(0.3)
    print("filtered:", scr.query_one("#h-list").option_count, "| preview:", str(scr.query_one("#h-preview").render()).splitlines()[-1])
    shot(app, "4-history")
    scr.query_one("#h-insert").press(); await pilot.pause(0.3)
    print("editor now:", repr(ed.text))
    await pilot.press("alt+h"); await pilot.pause(0.3); scr = app.screen
    scr.query_one("#h-tabs").active = "h-snip"; await pilot.pause(0.3)
    print("snippets:", scr.query_one("#s-list").option_count)
    ol = scr.query_one("#s-list", OptionList); ol.highlighted = 3; await pilot.pause(0.2)
    print("snippet preview:", str(scr.query_one("#s-preview").render()).splitlines()[0])
    scr.query_one("#s-insert").press(); await pilot.pause(0.3)
    print("inserted join:", "JOIN table_b" in ed.text)
    ed.select_all(); await pilot.press("alt+h"); await pilot.pause(0.3); scr = app.screen
    scr.query_one("#h-tabs").active = "h-snip"; scr.query_one("#s-name", Input).value = "my count"
    scr.query_one("#s-save").press(); await pilot.pause(0.3)
    print("mine saved:", [s["name"] for s in et.load_snippets() if s["mine"]])
    ol = scr.query_one("#s-list", OptionList); ol.highlighted = ol.option_count-1; await pilot.pause(0.1)
    scr.query_one("#s-del").press(); await pilot.pause(0.2)
    print("after delete:", [s["name"] for s in et.load_snippets() if s["mine"]])
    scr.query_one("#h-tabs").active = "h-hist"; await pilot.pause(0.1)
    scr.query_one("#h-run").press(); await pilot.pause(1.5)
    print("run again:", [l for l in outtext(app) if l.startswith("›")])
asyncio.run(start(go))
