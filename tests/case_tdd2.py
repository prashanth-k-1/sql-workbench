from common import *
fails=[]
async def run(app, pilot, sql, t=1.5):
    app.editor.text = sql; app.action_run(); await pilot.pause(t)
    return "\n".join(l.text for l in app.out.lines)
def dbs(app): return [str(n.label) for n in app.query_one("#dbtree").root.children if "zz_dd" in str(n.label)]
async def go(app, pilot):
    import prefs; prefs.set("safety", False)
    (S/"root"/"d.sql").write_text("SELECT 1;\n"); app.open_file(S/"root"/"d.sql"); await pilot.pause(0.3)
    await run(app, pilot, "CREATE DATABASE zz_dd;\nUSE zz_dd;\nCREATE TABLE t(id INT);\n")
    print("1 create+use:", app.db, dbs(app), str(app.query_one("#t-db").render()))
    if app.db != "zz_dd" or not dbs(app): fails.append("create/use")
    o = await run(app, pilot, "DROP DATABASE zz_dd;\n"); print("2 drop current:", repr(app.db), dbs(app), "|", o.splitlines()[-3])
    if app.db or dbs(app): fails.append("drop current")
    o = await run(app, pilot, "SELECT 1;\n"); print("3 next run:", o.splitlines()[-1])
    if "error" in o: fails.append("run after drop")
    # dropped from outside (another tool) while selected
    await run(app, pilot, "CREATE DATABASE zz_dd; USE zz_dd;"); dbx.execute("DROP DATABASE zz_dd")
    o = await run(app, pilot, "SELECT 1;\n"); print("4 dropped elsewhere:", [l for l in o.splitlines() if "⚠" in l or "✓" in l][:3], repr(app.db))
    if app.db or "✓" not in o: fails.append("dropped elsewhere")
    o = await run(app, pilot, "CREATE DATABASE zz_dd;\n"); print("5 create again ok:", "✓" in o.splitlines()[-1], dbs(app))
    app.close_session(); app.db = "zz_dd"; dbx.execute("DROP DATABASE zz_dd")   # fresh connection to a dropped db
    o = await run(app, pilot, "SELECT 2;\n"); print("6 fresh conn:", o.splitlines()[-1], repr(app.db))
    if "✓" not in o.splitlines()[-1]: fails.append("fresh conn")
    msgs=[]; app.notify = lambda m, **k: msgs.append(m)
    p = cx.new_profile("gone"); p["schema"] = "zz_nope"
    print("7 test:", cx.test(p, "")[1].replace("\n"," | "))
    app.switch_connection(p, ""); await pilot.pause(1.5); print("8 switch:", repr(app.db), msgs[:2])
    if app.db: fails.append("switch gone schema")
    print("FAILS", fails)
asyncio.run(start(go, size=(170,50)))
