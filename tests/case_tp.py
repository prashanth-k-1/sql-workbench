from common import *
import prefs
from results import ResultPane, CompareScreen
async def go(app, pilot):
    fails = []
    ed = app.editor; f = app.current
    # --- auto-save: the file is written a moment after typing stops
    prefs.set("autosave", True)
    ed.load_text(""); ed.focus(); await pilot.press(*"SELECT 42;"); await pilot.pause(1.6)
    print("on disk:", repr(f.read_text()))
    if f.read_text() != "SELECT 42;": fails.append("autosave")
    prefs.set("autosave", False)
    await pilot.press(*" -- x"); await pilot.pause(1.6)
    if "-- x" in f.read_text(): fails.append("autosave off still saved")
    prefs.set("autosave", True)
    # --- parameters: :city asks for a value, quoted text and comments are left alone
    prefs.set("params", {})
    ed.load_text("SELECT name, ':skip' AS t FROM customers WHERE city = :city -- :nope\n  AND id >= :min;")
    await pilot.press("alt+r"); await pilot.pause(0.6)
    scr = app.screen; print("dialog:", type(scr).__name__, [i.id for i in scr.query("Input")])
    if type(scr).__name__ != "ParamScreen" or [i.id for i in scr.query("Input")] != ["pm-city", "pm-min"]:
        fails.append("param dialog")
    await pilot.press(*"Hyd", "enter", "1", "enter"); await pilot.pause(1.5)
    out = "\n".join(outtext(app)); print(out[-400:])
    res = app.query_one("#results", TabbedContent)
    r1 = app.query_one("#result-1", ResultPane); print("rows:", r1.rows)
    if sorted(r[0] for r in r1.rows) != ["Lee", "Ravi"]: fails.append("param run")
    print("remembered:", prefs.get("params"))
    if prefs.get("params", {}).get("city") != "Hyd": fails.append("remember")
    # cancel: nothing runs
    await pilot.press("alt+r"); await pilot.pause(0.5)
    print("prefilled:", app.screen.query_one("#pm-city").value)
    await pilot.press("escape"); await pilot.pause(0.3)
    # --- pin: survives the next run
    ed.load_text("SELECT id, name FROM customers ORDER BY id;"); await pilot.press("alt+r"); await pilot.pause(1.5)
    app.query_one("#result-1", ResultPane).query_one("#r-pin").press(); await pilot.pause(0.8)
    pins = [p.id for p in app.query(ResultPane) if p.pinned]; print("pins:", pins, "active:", res.active)
    if pins != ["pin-1"]: fails.append("pin")
    ed.load_text("SELECT id, name FROM customers WHERE id > 1 ORDER BY id;"); await pilot.press("alt+r"); await pilot.pause(1.5)
    ids = [p.id for p in app.query(ResultPane)]; print("after rerun:", ids)
    if "pin-1" not in ids or "result-1" not in ids: fails.append("pin kept")
    # --- compare
    pin = app.query_one("#pin-1", ResultPane); pin.query_one("#r-compare").press(); await pilot.pause(0.6)
    scr = app.screen; print("compare:", type(scr).__name__)
    if not isinstance(scr, CompareScreen): fails.append("compare open")
    else:
        v = str(scr.query_one("#cmp-verdict").render()); print("verdict:", v)
        a, b = scr.query_one("#cmp-a").row_count, scr.query_one("#cmp-b").row_count; print("only a/b:", a, b)
        if a != 1 or b != 0: fails.append("compare counts")
        shot(app, "compare")
        await pilot.press("escape"); await pilot.pause(0.3)
    pin.query_one("#r-unpin").press(); await pilot.pause(0.5)
    if any(p.pinned for p in app.query(ResultPane)): fails.append("unpin")
    print("FAILS", fails)
asyncio.run(start(go, size=(180, 50)))
