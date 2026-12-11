from common import *
import results
CLIP=[]; results.copy_text = lambda app, t: CLIP.append(t)
from workbench import DbTree
async def pick(app, pilot, key):
    ol = app.screen.query_one("#pick-list"); ol.highlighted = ol.get_option_index(key); await pilot.press("enter"); await pilot.pause(0.5)
def node(tree, data):
    for n in tree._all_nodes():
        if n.data == data: return n
async def menu_on(app, pilot, data):
    tree = app.query_one(DbTree)
    n = node(tree, data); n.parent.expand(); await pilot.pause(0.2)
    if n.parent.parent: n.parent.parent.expand(); await pilot.pause(0.2)
    tree.move_cursor(n); tree.focus(); await pilot.press("m"); await pilot.pause(0.4)
    return type(app.screen).__name__
async def go(app, pilot):
    fails=[]
    app.action_sidebar_db() if hasattr(app,"action_sidebar_db") else None
    tree = app.query_one(DbTree); tree.rebuild("zz_feat"); await pilot.pause(0.3)
    # database menu: copy CREATE, send name
    print("db menu", await menu_on(app, pilot, ("db","zz_feat")))
    await pick(app, pilot, "copy"); await pick(app, pilot, "create"); print("  copy create:", CLIP[-1][:60])
    if "CREATE DATABASE" not in CLIP[-1]: fails.append("db create")
    # table menu: each copy text
    for what in ("name","select","insert","update","delete","create"):
        await menu_on(app, pilot, ("table","zz_feat","orders")); await pick(app, pilot, "copy"); await pick(app, pilot, what)
        print(f"  table {what}:", CLIP[-1].replace("\n"," ")[:95])
    # send UPDATE to editor
    app.editor.text = "SELECT 1;"; app.editor.move_cursor((0,3))
    await menu_on(app, pilot, ("table","zz_feat","orders")); await pick(app, pilot, "send"); await pick(app, pilot, "update")
    print("  editor now:", app.editor.text.replace("\n"," | ")[:120])
    if "UPDATE `zz_feat`.`orders`" not in app.editor.text or not app.editor.text.startswith("SELECT 1;"): fails.append("send update")
    # select rows runs
    await menu_on(app, pilot, ("table","zz_feat","customers")); await pick(app, pilot, "select_rows"); await pilot.pause(1.0)
    from results import ResultPane
    rp = list(app.query(ResultPane)); print("  select rows ->", rp[-1].nrows() if rp else None, "rows")
    if not rp or rp[-1].nrows()!=4: fails.append("select rows")
    # column menu
    await menu_on(app, pilot, ("col","zz_feat","orders","amount")); await pick(app, pilot, "copy_name"); print("  col name:", CLIP[-1])
    # truncate notes (confirm), drop big? use notes for drop via typed confirm
    await menu_on(app, pilot, ("table","zz_feat","notes")); await pick(app, pilot, "truncate")
    print("  confirm:", type(app.screen).__name__); app.screen.query_one("#yes").press(); await pilot.pause(0.6)
    print("  notes rows:", dbx.query("SELECT COUNT(*) FROM zz_feat.notes")[1][0][0])
    await menu_on(app, pilot, ("table","zz_feat","notes")); await pick(app, pilot, "drop_table")
    scr = app.screen; print("  drop confirm:", type(scr).__name__, "yes disabled before typing:", scr.query_one("#yes").disabled)
    inp = scr.query("Input").first(); inp.value = "notes"; await pilot.pause(0.2); scr.query_one("#yes").press(); await pilot.pause(0.6)
    print("  notes exists:", "notes" in [t for t,_ in dbx.tables("zz_feat")])
    # view object menu
    print("  view menu", await menu_on(app, pilot, ("object","zz_feat","VIEW","big_orders")))
    await pick(app, pilot, "copy_create"); print("  view create:", CLIP[-1][:60].replace("\n"," "))
    # set current db
    await menu_on(app, pilot, ("db","zz_feat2")); await pick(app, pilot, "set_db"); print("  db now:", app.db)
    if app.db != "zz_feat2": fails.append("set_db")
    shot(app,"DBM")
    print("FAILS", fails)
asyncio.run(start(go, size=(180,55)))
