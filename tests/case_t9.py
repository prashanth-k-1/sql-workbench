from common import *
import compare
from workbench import ERPane
from textual.widgets import TextArea
async def go(app, pilot):
    await app._open_pane(ERPane("zz_feat")); await pilot.pause(0.8)
    er = app.query_one(ERPane)
    # remove relationship orders->customers via picker
    er.query_one("#er-unrel").press(); await pilot.pause(0.4)
    print("picker items:", app.screen.query_one("#pick-list").option_count)
    app.screen.query_one("#pick-list").highlighted = 0; await pilot.press("enter"); await pilot.pause(0.6)
    print("fks now:", [(f["table"], f["column"]) for f in dbx.foreign_keys("zz_feat")])
    # add it back with child picker
    er.query_one("#er-rel").press(); await pilot.pause(0.5); scr = app.screen
    scr.query_one("#f-child").value = "orders"; await pilot.pause(0.3)
    scr.query_one("#f-col").value = "customer_id"; scr.query_one("#f-table").value = "customers"; await pilot.pause(0.3)
    print("rel sql:", scr.sql()); shot(app, "9-rel")
    scr.query_one("#f-ok").press(); await pilot.pause(0.6)
    print("fks back:", [(f["table"], f["column"], f["ref_table"]) for f in dbx.foreign_keys("zz_feat")])
    m = dbx.model_sql("zz_feat"); print("model lines:", len(m.splitlines()), "| has view:", "VIEW" in m, "| has DELIMITER:", "DELIMITER //" in m)
    # model script re-creates into a fresh db
    import subprocess
    r = subprocess.run(["mysql","-u","root"], input=m.replace("`zz_feat`","`zz_feat3`"), capture_output=True, text=True)
    print("model replay:", r.returncode, r.stderr[:200], "| tables:", [t for t,_ in dbx.tables("zz_feat3")])
    await app.run_action("close_tab"); await pilot.pause(0.3)
    # compare
    await app._open_pane(compare.ComparePane()); await pilot.pause(0.6)
    cp = app.query_one("#compare-pane"); cp.query_one("#cmp-src").value = "zz_feat"; cp.query_one("#cmp-dst").value = "zz_feat2"; await pilot.pause(0.2)
    cp.query_one("#cmp-go").press(); await pilot.pause(0.8)
    g = cp.query_one("#cmp-grid"); print("diffs:", g.row_count)
    for i in range(min(g.row_count, 14)): print("  ", " | ".join(str(c) for c in g.get_row_at(i)))
    shot(app, "9-compare")
    script = cp.script
    r = subprocess.run(["mysql","-u","root"], input=script, capture_output=True, text=True); print("apply script:", r.returncode, r.stderr[:300])
    cp.query_one("#cmp-go").press(); await pilot.pause(0.8)
    print("after sync diffs:", [" | ".join(str(c) for c in g.get_row_at(i)) for i in range(g.row_count)])
asyncio.run(start(go, size=(170, 55)))
