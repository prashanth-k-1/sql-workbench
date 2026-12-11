from common import *
import shortcuts
fails=[]
async def go(app, pilot):
    f = S/"root"/"ui.sql"; f.write_text("SELECT * FROM customers WHERE id < 3;\n"); app.open_file(f); await pilot.pause(0.3)
    app.action_run(); await pilot.pause(1.2); app.action_run(); await pilot.pause(1.2)
    # snippet
    app.editor.text = ""; app.editor.focus(); await pilot.pause(0.1)
    for ch in "ins": await pilot.press(ch)
    await pilot.press("tab"); await pilot.pause(0.2)
    print("snippet:", repr(app.editor.text), app.editor.cursor_location)
    if not app.editor.text.startswith("INSERT INTO table_name") or app.editor.cursor_location != (1, 8): fails.append("snippet")
    app.editor.text = "SELECT * FROM customers WHERE id < 3;\n"
    shot(app, "UI1")
    app.action_more(); await pilot.pause(0.5); shot(app, "UI1M")
    ol = app.screen.query_one("#pick-list"); print("first highlighted:", ol.highlighted, ol.get_option_at_index(ol.highlighted or 0).id)
    app.pop_screen()
    app.push_screen(shortcuts.KeysScreen()); await pilot.pause(0.4); shot(app, "UI1K"); app.pop_screen()
    import timeline
    await app._open_pane(timeline.TimelinePane()); await pilot.pause(0.6); shot(app, "UI1T")
    txt = str(app.query_one("#tl-text").render()); print("timeline:", txt.splitlines()[:6])
    if "run(s)" not in txt: fails.append("timeline")
    print("FAILS", fails)
asyncio.run(start(go, size=(170,46)))
