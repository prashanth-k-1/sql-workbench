from common import *
import json, results
from results import ResultPane
CLIP=[]
results.copy_text = lambda app, t: CLIP.append(t)
def fake_finder(app, path):
    app.finder = lambda kind, cb, *a, **k: app.call_later(cb, str(path))
async def run(app, pilot, sql):
    for p in list(app.query(ResultPane)): pass
    app.editor.text = sql; app.action_run(); await pilot.pause(1.3)
    return list(app.query(ResultPane))[-1]
async def go(app, pilot):
    fails=[]
    rp = await run(app, pilot, "SELECT id, name, city FROM customers ORDER BY id;\n")
    names = [rp.value_at(i,1) for i in range(rp.nrows())]; print("rows", names)
    for key in ("copy","copy_q","row_tab","row_json","row_ins","rows_csv"):
        rp.menu_action(key, 0, 1); await pilot.pause(0.05)
    for k,c in zip(("copy","copy_q","row_tab","row_json","row_ins","rows_csv"), CLIP): print(f"  {k:9}", repr(c)[:90])
    if len(CLIP)!=6 or "INSERT" not in CLIP[4] or json.loads(CLIP[3])["id"]!=1: fails.append("copies")
    rp.menu_action("upper",0,1); rp.menu_action("lower",1,1); rp.menu_action("cap",2,2); rp.menu_action("null",3,2)
    rp.menu_action("upper",0,0)   # not text -> warning, no change
    print("changes", rp.changes)
    rp.menu_action("del",3,0); print("deleted", rp.deleted)
    # value viewer from menu then keep
    rp.menu_action("value",1,1); await pilot.pause(0.4); print("viewer", type(app.screen).__name__); await pilot.press("escape"); await pilot.pause(0.2)
    rp.deleted.clear(); rp.fill()
    await pilot.click("#r-apply"); await pilot.pause(0.6)
    if type(app.screen).__name__!="Screen" and app.screen.query("#yes"): app.screen.query_one("#yes").press(); await pilot.pause(0.8)
    _, rows = dbx.query("SELECT id,name,city FROM zz_feat.customers ORDER BY id"); print("db now", rows)
    if rows[0][1] != "RAVI" or rows[1][1] != "anu" or rows[3][2] != "Hyd": fails.append("apply menu edits")
    shot(app,"V0")
    # BLOB / value viewer buttons
    rp = await run(app, pilot, "SELECT id, info, raw FROM docs ORDER BY id;\n")
    rp.grid.move_cursor(row=0, column=2); rp.open_value(); await pilot.pause(0.5)
    vs = app.screen; print("blob kind", vs.kind())
    await pilot.click("#vv-hex"); await pilot.pause(0.2); shot(app,"V1")
    print("hex shows", str(vs.query_one("#vv-picture").render())[:60] if vs.query_one("#vv-switch").current=="vv-pic" else vs.query_one("#vv-text").text[:60])
    await pilot.click("#vv-copy"); await pilot.pause(0.1); print("copied", repr(CLIP[-1])[:40])
    fake_finder(app, S/"blob.bin"); await pilot.click("#vv-save"); await pilot.pause(0.4)
    print("saved bytes", (S/"blob.bin").read_bytes() if (S/"blob.bin").exists() else None)
    if not (S/"blob.bin").exists() or (S/"blob.bin").read_bytes()!=b"\x01\x02\x03": fails.append("save blob")
    (S/"new.bin").write_bytes(b"\xff\x00ab"); fake_finder(app, S/"new.bin")
    if vs.query("#vv-load"):
        await pilot.click("#vv-load"); await pilot.pause(0.4)
        await pilot.pause(0.3); print("after load screen", type(app.screen).__name__)
    else: fails.append("no load btn")
    print("change", rp.changes)
    if rp.changes.get((0,2)) != b"\xff\x00ab": fails.append("load binary")
    # JSON: formatted / one line / save / set null
    rp.grid.move_cursor(row=0, column=1); rp.open_value(); await pilot.pause(0.5); vs = app.screen
    await pilot.click("#vv-compact"); await pilot.pause(0.2); print("one line", vs.query_one("#vv-text").text)
    await pilot.click("#vv-pretty"); await pilot.pause(0.2); print("pretty lines", vs.query_one("#vv-text").text.count("\n"))
    fake_finder(app, S/"v.json"); await pilot.click("#vv-save"); await pilot.pause(0.4); print("json saved", (S/"v.json").read_text()[:40].replace("\n"," "))
    await pilot.click("#vv-null"); await pilot.pause(0.3)
    print("changes", rp.changes)
    await pilot.click("#r-apply"); await pilot.pause(0.6)
    if app.screen.query("#yes"): app.screen.query_one("#yes").press(); await pilot.pause(0.8)
    _, rows = dbx.query("SELECT id, info, HEX(raw) FROM zz_feat.docs ORDER BY id"); print("docs now", rows)
    if rows[0][1] is not None or rows[0][2] != "FF006162": fails.append("blob/json apply")
    print("FAILS", fails)
asyncio.run(start(go, size=(180,55)))
