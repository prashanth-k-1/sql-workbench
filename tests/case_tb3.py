from common import *
import results
from results import ResultPane
CLIP=[]; results.copy_text = lambda app, t: CLIP.append(t)
def fake_finder(app, path):
    app.finder = lambda kind, cb, *a, **k: app.call_later(cb, str(path))
async def more(app, pilot, key):
    app.action_more(); await pilot.pause(0.3)
    ol = app.screen.query_one("#pick-list")
    ol.highlighted = ol.get_option_index(key); await pilot.press("enter"); await pilot.pause(0.8)
async def go(app, pilot):
    fails=[]
    app.editor.text = "SELECT id, name FROM customers ORDER BY id;\n"; app.action_run(); await pilot.pause(1.2)
    rp = list(app.query(ResultPane))[-1]
    # Export each format through the button + picker + (fake) Finder
    for fmt in ("csv","json","xml","html","md","sql","tsv"):
        fake_finder(app, S/f"exp-out"); await pilot.click("#r-export"); await pilot.pause(0.3)
        ol = app.screen.query_one("#pick-list"); ol.highlighted = ol.get_option_index(fmt); await pilot.press("enter"); await pilot.pause(0.4)
        f = S/f"exp-out.{fmt}"; ok = f.exists() and "Ravi" in f.read_text()
        print(f"export {fmt}: {ok}", f.read_text()[:50].replace("\n"," ") if f.exists() else "")
        if not ok: fails.append("export "+fmt)
    b = app.query("#r-inserts").last(); b.post_message(b.Pressed(b)); await pilot.pause(0.3); print("inserts", CLIP[-1][:70].replace("\n"," "))
    if "INSERT INTO `customers`" not in CLIP[-1]: fails.append("inserts")
    # More menu items
    await more(app, pilot, "as_text"); print("as_text: last result is text?", "+----" in str(app.out.lines[-1].text if app.out.lines else "") or any("+--" in l.text for l in app.out.lines[-12:]))
    app.editor.text = "SELECT c.name FROM customers c JOIN orders o ON o.customer_id=c.id;\n"; app.editor.move_cursor((0,3))
    await more(app, pilot, "visual"); print("visual ->", app.query_one("#results").active)
    if app.query_one("#results").active != "explain-pane": fails.append("visual")
    await more(app, pilot, "visual_an"); await pilot.pause(0.5)
    from editor_tools import ExplainPane
    ep = app.query_one(ExplainPane); print("analyze flag", getattr(ep, "vreal", None), getattr(ep,"analyze",None))
    shot(app, "M1")
    s0 = app.stop_on_error; await more(app, pilot, "stop_err"); print("stop_err", s0, "->", app.stop_on_error)
    if app.stop_on_error == s0: fails.append("stop_err")
    await more(app, pilot, "stop_err")
    a0 = app.autocommit; app.action_toggle_autocommit(); await pilot.pause(0.5); print("auto", a0, "->", app.autocommit)
    if app.autocommit == a0: fails.append("auto")
    app.action_toggle_autocommit(); await pilot.pause(0.5)
    h0 = app.help_on; await more(app, pilot, "help"); print("help", h0, "->", app.help_on, "panel shown", app.query_one("#helppanel").display)
    await pilot.press("f1"); await pilot.pause(0.3); print("F1 back ->", app.help_on, app.query_one("#helppanel").display)
    if app.help_on != h0: fails.append("f1")
    w0 = app.editor.soft_wrap; await more(app, pilot, "wrap"); print("wrap", w0, "->", app.editor.soft_wrap)
    if app.editor.soft_wrap == w0: fails.append("wrap")
    # history: two statements ran; prev should give the NEWEST first
    import editor_tools as et
    hist = et.load_history(); print("history order:", [h["sql"][:30] for h in hist[:3]])
    app.editor.text = "\n"; app.editor.move_cursor((0,0))
    app.action_prev_command(); await pilot.pause(0.3); print("prev 1:", app.editor.text.strip()[:60])
    await pilot.press("alt+up"); await pilot.pause(0.2); print("prev 2:", app.editor.text.strip()[:60])
    await pilot.press("alt+down"); await pilot.pause(0.2); print("next  :", app.editor.text.strip()[:60])
    await more(app, pilot, "limit")
    ol = app.screen.query_one("#pick-list"); ol.highlighted = ol.get_option_index("100"); await pilot.press("enter"); await pilot.pause(0.3)
    print("limit", app.query_one("#limit").value)
    if app.query_one("#limit").value != 100: fails.append("limit")
    await more(app, pilot, "search"); print("search ->", type(app.screen).__name__); await pilot.press("escape")
    print("FAILS", fails)
asyncio.run(start(go, size=(220,55)))
