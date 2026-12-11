from common import *
import practice
practice.LAB_FILE = S/"lab.sqlite"; practice.LAB_FILE.unlink(missing_ok=True)
fails = []
async def go(app, pilot):
    p = cx.new_profile("lite"); p.update(engine="sqlite", file=str(S/"x.sqlite"), schema=str(S/"x.sqlite"))
    app.switch_connection(p, ""); await pilot.pause(1)
    app.action_practice(); await pilot.pause(2.5)
    print("active:", dbx.ACTIVE.get("name"), "file:", app.current and app.current.name)
    # every exercise: its own expected answer must pass on SQLite
    for ex in practice.EXERCISES:
        sql = ex[3] if not ex[3].startswith("INDEX:") else "CREATE INDEX idx_d ON orders(order_date)"
        ok, fb = practice.check(ex[0], sql)
        if not ok: fails.append(ex[0]); print("FAIL", ex[0], fb)
    ok, fb = practice.check("b1", "SELECT name FROM customers"); print("wrong ->", ok, fb[0])
    # real UI check via F2
    app.editor.text = "SELECT * FROM customers;"; app.editor.move_cursor((0, 3))
    panel = app.query_one("#practice"); panel.current = "b1"; await pilot.press("f2"); await pilot.pause(1.5)
    print("F2:", str(app.query_one("#pr-feedback").render())[:60])
    # coach on sqlite in the app
    app.editor.text = "SELECT nme FROM customers;"; app.action_run(); await pilot.pause(1.5)
    print("coach:", [str(l.text)[:70] for l in app.out.lines[-4:]] if hasattr(app.out,'lines') else '')
    shot(app, "PRLITE")
    print("FAILS", fails)
asyncio.run(start(go, size=(170,46)))
