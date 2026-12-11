from common import *
async def go(app, pilot):
    fails=[]
    def tx(): return str(app.query_one('#t-tx').render())
    print("badge0", tx())
    app.editor.text = "UPDATE customers SET city='ZZZ' WHERE id=1;\nSELECT city FROM customers WHERE id=1;\n"
    app.action_toggle_autocommit(); await pilot.pause(0.6)
    print("badge after auto off", tx(), app.autocommit)
    if app.autocommit: fails.append("autocommit still on")
    app.action_run(); await pilot.pause(1.5)
    print("badge after update", tx(), app.in_tx)
    if not app.in_tx: fails.append("tx not open")
    other = dbx.query("SELECT city FROM zz_feat.customers WHERE id=1")[1][0][0]
    print("other session sees", other)
    if other == "ZZZ": fails.append("uncommitted visible elsewhere")
    print([l for l in outtext(app) if "↳" in l or "transaction" in l][:4])
    shot(app,"X1")
    await pilot.click("#b-rollback"); await pilot.pause(0.8)
    v = dbx.query("SELECT city FROM zz_feat.customers WHERE id=1")[1][0][0]
    print("after rollback", v, tx())
    if v != "Hyd" or app.in_tx: fails.append("rollback failed")
    app.action_run(); await pilot.pause(1.5)
    await pilot.click("#b-commit"); await pilot.pause(0.8)
    v = dbx.query("SELECT city FROM zz_feat.customers WHERE id=1")[1][0][0]
    print("after commit", v, tx())
    if v != "ZZZ": fails.append("commit failed")
    # session persists: variables + temp tables
    app.editor.text = "SET @n := 41;\nCREATE TEMPORARY TABLE tt(a INT);\n"
    app.action_run(); await pilot.pause(1.2)
    app.editor.text = "SELECT @n + 1 AS v, (SELECT COUNT(*) FROM tt) AS t;\n"
    app.action_run(); await pilot.pause(1.2)
    rp = app.query_one(ResultPane)
    print("session vars", rp.rows)
    if rp.rows != [[42, 0]]: fails.append("session not kept")
    # stop on error
    app.stop_on_error = True
    app.editor.text = "SELECT 1;\nSELECT nope FROM nothing;\nSELECT 3;\n"
    app.action_run(); await pilot.pause(1.2)
    o = outtext(app)
    if not any("Stop on error" in l for l in o) or any("SELECT 3" in l for l in o): fails.append("stop on error")
    # results as text
    app.stop_on_error = False
    app.editor.text = "SELECT id, name, city FROM customers ORDER BY id;\n"
    app.action_run_as_text(); await pilot.pause(1.2)
    o = outtext(app); print("\n".join(o[:12]))
    if not any(l.startswith("| id") for l in o): fails.append("text table")
    # turn autocommit back on
    app.action_toggle_autocommit(); await pilot.pause(0.6)
    print("final", tx())
    # quit with open tx asks
    app.action_toggle_autocommit(); await pilot.pause(0.5)
    app.editor.text = "DELETE FROM notes WHERE txt='a';\n"; app.action_run(); await pilot.pause(1.2)
    app.action_quit_app(); await pilot.pause(0.5)
    print("quit asks:", type(app.screen).__name__)
    if type(app.screen).__name__ != "PickScreen": fails.append("no quit question")
    await pilot.press("down"); await pilot.press("enter"); await pilot.pause(1.0)
    n = dbx.query("SELECT COUNT(*) FROM zz_feat.notes")[1][0][0]
    print("notes after rollback-quit", n)
    if n != 2: fails.append("quit rollback")
    print("FAILS", fails)
from results import ResultPane
asyncio.run(start(go, size=(170,50)))
