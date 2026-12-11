from common import *
import backup, shutil
BK = S/"bk"; shutil.rmtree(BK, ignore_errors=True)
async def go(app, pilot):
    await app._open_pane(backup.BackupPane("zz_feat")); await pilot.pause(0.8)
    p = app.query_one(backup.BackupPane)
    p.query_one("#bk-folder").value = str(BK); await pilot.pause(0.2)
    print("files note:", str(p.query_one("#bk-files").render())[:80])
    p.query_one("#bk-go").press()
    for _ in range(40):
        await pilot.pause(0.3)
        if not p.busy: break
    print("progress:", str(p.query_one("#bk-progress").render()))
    for l in p.query_one("#bk-log").lines: print("  log:", l.text[:150])
    f = next(BK.glob("zz_feat-*.sql")); txt = f.read_text()
    print("dump has: view", "big_orders" in txt, "| proc", "p_count" in txt, "| trigger", "trg_city" in txt, "| CREATE DATABASE", "CREATE DATABASE" in txt)
    print("recent list:", p.query_one("#rs-recent").option_count)
    p.query_one("#rs-recent").highlighted = 0; p.query_one("#rs-recent").action_select(); await pilot.pause(0.3)
    print("file:", p.query_one("#rs-file").value[-30:], "target:", p.query_one("#rs-target").value, p.query_one("#rs-newname").value)
    p.query_one("#rs-target").value = "__new__"; p.query_one("#rs-newname").value = "zz_feat_copy"; await pilot.pause(0.2)
    shot(app, "b1")
    p.query_one("#rs-go").press(); await pilot.pause(0.4)
    print("confirm:", type(app.screen).__name__); app.screen.query_one("#yes").press()
    for _ in range(40):
        await pilot.pause(0.3)
        if not p.busy: break
    print("progress:", str(p.query_one("#bk-progress").render()))
    for l in p.query_one("#bk-log").lines[-3:]: print("  log:", l.text[:150])
    for t in ("customers","orders","notes","big_orders"):
        print(t, dbx.query(f"SELECT COUNT(*) FROM zz_feat_copy.{t}")[1][0][0], end="  ")
    print("| proc:", dbx.query("SELECT COUNT(*) FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA='zz_feat_copy'")[1][0][0],
          "trigger:", dbx.query("SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA='zz_feat_copy'")[1][0][0])
    # restore a broken file: stop at error, then force
    bad = S/"bad.sql"; bad.write_text("CREATE TABLE ok1(a INT);\nTHIS IS NOT SQL;\nCREATE TABLE ok2(a INT);\n")
    for force in (False, True):
        p.query_one("#rs-file").value = str(bad); p.query_one("#rs-target").value = "zz_feat_copy"
        p.query_one("#rs-force").value = force; p.query_one("#rs-go").press(); await pilot.pause(0.4); app.screen.query_one("#yes").press()
        for _ in range(30):
            await pilot.pause(0.3)
            if not p.busy: break
        print("force", force, "->", str(p.query_one("#bk-progress").render())[:90], "| ok2 exists:",
              bool(dbx.query("SHOW TABLES FROM zz_feat_copy LIKE 'ok2'")[1]))
    shot(app, "b2")
    dbx.execute("DROP DATABASE zz_feat_copy")
asyncio.run(start(go, size=(170, 55)))
