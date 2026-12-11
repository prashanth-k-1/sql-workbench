from common import *
import prefs, snapshot
from editor_tools import PickScreen
fails=[]
def out(app): return "\n".join(l.text for l in app.out.lines)
async def go(app, pilot):
    f = S/"root"/"learn.sql"
    f.write_text("CREATE TABLE pets(id INT PRIMARY KEY, name TEXT);\nINSERT INTO pets VALUES (1,'Tom');\nSELECT * FROM pets;\n")
    app.open_file(f); await pilot.pause(0.3)
    app.action_run(); await pilot.pause(1.5)
    app.action_run(); await pilot.pause(1.5); o = out(app)
    print("RUN AGAIN:", [l for l in o.splitlines() if "ERROR" in l or "💡" in l or l.startswith("   ")][:4])
    if "💡" not in o: fails.append("coach")
    app.action_run_new(); await pilot.pause(1.5); o = out(app)
    print("RUN NEW:", [l for l in o.splitlines() if "skipped" in l or "ERROR" in l or "✓" in l])
    if "ERROR" in o or "2 statement(s) skipped" not in o: fails.append("run new")
    # editing a statement makes it run again
    f.write_text(f.read_text().replace("(1,'Tom')", "(2,'Jerry')")); app.open_file(f); app.editor.text = f.read_text()
    app.action_run_new(); await pilot.pause(1.5); o = out(app); print("EDITED:", [l for l in o.splitlines() if "skipped" in l or "✓ 1 row(s) affected" in l][:3])
    # safety: DELETE without WHERE
    app.editor.text = "DELETE FROM pets;\n"; app.action_run(); await pilot.pause(0.6)
    scr = app.screen; print("SAFETY dialog:", type(scr).__name__, str(scr.t).splitlines()[1:3] if hasattr(scr,"t") else "")
    if not isinstance(scr, PickScreen): fails.append("safety prompt")
    else:
        shot(app, "SAFETY"); scr.dismiss("snap"); await pilot.pause(3)
        o = out(app); print("AFTER:", [l for l in o.splitlines() if "📸" in l or "affected" in l])
        n = dbx.query("SELECT COUNT(*) FROM zz_feat.pets")[1][0][0]; print("rows now", n)
        snaps = snapshot.snapshots("zz_feat"); print("snapshots:", [snapshot.describe(p) for _, p in snaps])
        snapshot.restore("zz_feat", snaps[0][1])
        n2 = dbx.query("SELECT COUNT(*) FROM zz_feat.pets")[1][0][0]; print("after restore", n2)
        if n != 0 or n2 != 2: fails.append("snapshot restore")
        app.editor.text = "SELECT * FROM pets;"; app.action_run(); await pilot.pause(1.2); print("query after restore:", out(app).splitlines()[-1])
        if "error" in out(app).splitlines()[-1]: fails.append("session after restore")
        for _, p in snaps: snapshot.delete(p)
    snapshot.open_menu(app); await pilot.pause(0.4); shot(app, "SNAPMENU"); app.pop_screen()
    print("FAILS", fails)
asyncio.run(start(go, size=(160,45)))
