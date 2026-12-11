from common import *
import model, json
from model import ModelPane, TableScreen, RelationshipScreen, ScriptScreen
from workbench import FormScreen
from textual.widgets import TextArea
OUT = os.path.abspath("mdl")
async def go(app, pilot):
    fails=[]
    async def settle(t=0.5): await pilot.pause(t)
    model.start_menu(app); await settle()
    lst = app.screen.query_one("#pick-list"); lst.highlighted = 0; lst.action_select(); await settle(0.8)
    mp = app.query_one(ModelPane)
    # table 1
    await pilot.click("#mdl-add"); await settle()
    assert isinstance(app.screen, TableScreen)
    app.screen.query_one("#mt-name").value = "authors"
    app.screen.query_one("#mt-cols").text = "id INT PRIMARY KEY AUTO_INCREMENT\nname VARCHAR(80) NOT NULL\nUNIQUE INDEX uq_name (name)"
    await settle(0.2); app.screen.query_one("#ok").press(); await settle()
    # bad table stays open with message
    await pilot.click("#mdl-add"); await settle()
    app.screen.query_one("#mt-name").value = "authors"; await settle(0.2)
    msg = str(app.screen.query_one("#mt-msg").render()); print("dup name msg:", msg)
    if "already" not in msg: fails.append("dup check")
    app.screen.query_one("#mt-name").value = "books"
    app.screen.query_one("#mt-cols").text = "id INT PRIMARY KEY AUTO_INCREMENT\ntitle VARCHAR(200) NOT NULL\nauthor_id INT\nprice DECIMAL(6,2) DEFAULT 0"
    await settle(0.2); app.screen.query_one("#ok").press(); await settle()
    # relationship
    await pilot.click("#mdl-rel"); await settle()
    s = app.screen
    s.query_one("#mr-child").value = "books"; await settle(0.2)
    s.query_one("#mr-ccol").value = "author_id"
    s.query_one("#mr-parent").value = "authors"; await settle(0.2)
    print("parent col auto:", s.query_one("#mr-pcol").value)
    s.query_one("#mr-del").value = "SET NULL"; s.query_one("#ok").press(); await settle()
    print("fks:", mp.model["fks"])
    if len(mp.model["fks"])!=1: fails.append("rel")
    shot(app, "MDL1")
    # save
    app.finder = lambda kind, cb, *a, **k: app.call_later(cb, f"{OUT}/library")
    await pilot.click("#mdl-save"); await settle()
    saved = json.load(open(f"{OUT}/library.sqlmodel")); print("saved tables:", list(saved["tables"]), "layout:", saved["layout"], "dirty", mp.dirty)
    if mp.dirty or "books" not in saved["tables"]: fails.append("save")
    # reopen from file tree path
    app.open_file(Path(f"{OUT}/library.sqlmodel")); await settle()
    print("panes:", len(app.query(ModelPane)))
    # forward engineer
    mp = app.query(ModelPane).last()
    app.query_one("#work").active = mp.id; await settle()
    mp.query_one("#mdl-forward").press(); await settle()
    assert isinstance(app.screen, FormScreen), app.screen
    app.screen.query_one("#f-db").value = "zz_model_fwd"; app.screen.query_one("#ok").press(); await settle()
    assert isinstance(app.screen, ScriptScreen), app.screen
    print("script head:", app.screen.sql.splitlines()[3:6])
    app.screen.query_one("#ok").press(); await settle(1.5)
    _, rows = dbx.query("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA='zz_model_fwd' ORDER BY 1"); print("created:", rows)
    _, rows2 = dbx.query("SELECT DELETE_RULE FROM information_schema.REFERENTIAL_CONSTRAINTS WHERE CONSTRAINT_SCHEMA='zz_model_fwd'"); print("rule:", rows2)
    if [r[0] for r in rows] != ["authors","books"] or rows2[0][0]!="SET NULL": fails.append("forward")
    # forward again into same db -> refused
    mp.query_one("#mdl-forward").press(); await settle()
    app.screen.query_one("#f-db").value = "zz_model_fwd"; app.screen.query_one("#ok").press(); await settle()
    print("second forward screen:", type(app.screen).__name__)
    # change model: add column to books via edit, then sync
    mp.canvas.selected = "books"; mp._press("mdl-edit"); await settle()
    ta = app.screen.query_one("#mt-cols"); ta.text = ta.text + "\npublished DATE"; await settle(0.2)
    app.screen.query_one("#ok").press(); await settle()
    mp._press("mdl-sync"); await settle()
    l = app.screen.query_one("#pick-list"); l.highlighted = 0; l.action_select(); await settle()
    l = app.screen.query_one("#pick-list"); keys=[o.id for o in l._options]; l.highlighted = keys.index("zz_model_fwd"); l.action_select(); await settle(2.0)
    print("sync screen:", type(app.screen).__name__)
    if isinstance(app.screen, ScriptScreen):
        print("note:", app.screen.note.splitlines()[:3]); print([x for x in app.screen.sql.splitlines() if "ALTER" in x or "ADD" in x][:3])
        app.screen.query_one("#ok").press(); await settle(1.5)
    cols = [c["name"] for c in dbx.columns("zz_model_fwd","books")]; print("books cols:", cols)
    if "published" not in cols: fails.append("sync")
    _, tmp = dbx.query("SHOW DATABASES LIKE 'zz_sqlpractice_model%'"); print("temp dbs left:", tmp)
    if tmp: fails.append("temp db left")
    # sync again -> nothing to change
    mp._press("mdl-sync"); await settle()
    l = app.screen.query_one("#pick-list"); l.highlighted = 0; l.action_select(); await settle()
    l = app.screen.query_one("#pick-list"); keys=[o.id for o in l._options]; l.highlighted = keys.index("zz_model_fwd"); l.action_select(); await settle(2.0)
    print("second sync screen:", type(app.screen).__name__)
    # export png
    app.finder = lambda kind, cb, *a, **k: app.call_later(cb, f"{OUT}/library")
    mp._press("mdl-export"); await settle()
    l = app.screen.query_one("#pick-list"); keys=[o.id for o in l._options]; l.highlighted = keys.index("png"); l.action_select(); await settle(1.5)
    print("files:", sorted(os.listdir(OUT)))
    if "library.png" not in os.listdir(OUT): fails.append("export")
    shot(app, "MDL2")
    print("FAILS", fails)
asyncio.run(start(go, size=(180,50)))
