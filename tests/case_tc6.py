from common import *
import scripting
scripting.PLUGINS = S/"plug"
async def go(app, pilot):
    fails=[]
    pane = scripting.open_scripting(app); await pilot.pause(0.8)
    inp = pane.query_one("#sc-in")
    async def say(line, t=0.6):
        inp.value = line; await pilot.press("enter"); await pilot.pause(t)
    def log(): return "\n".join(l.text for l in pane.out.lines)
    await say("1 + 2")
    await say("sp.show(sp.query('SELECT id, name FROM customers ORDER BY id LIMIT 2'))", 1.0)
    await say("for t in sp.tables():"); await say("    print('T:', t)"); await say("", 1.0)
    await say("1/0")
    await say("def broken(:")
    await say("x = sp.columns('orders'); len(x)")
    await say("sp.insert('-- from the shell')", 1.0)
    await say("sp")
    L = log(); print(L[-1600:])
    for want in ("3", "| Ravi", "T: customers", "ZeroDivisionError", "SyntaxError", "<sp: query"):
        if want not in L: fails.append("missing "+want)
    print("editor has insert:", "-- from the shell" in app.editor.text)
    if "-- from the shell" not in app.editor.text: fails.append("insert")
    # history
    inp.focus(); await pilot.press("up"); await pilot.pause(0.1); print("history up ->", inp.value)
    # plugins
    (S/"plug").mkdir(exist_ok=True) if False else None
    plugs = scripting.list_plugins(); print("plugins:", [(p['name'], p['error']) for p in plugs])
    (S/"plug"/"bad.py").write_text("NAME='Bad one'\nimport nosuchmodule\n")
    plugs = scripting.list_plugins(); print("with bad:", [(p['name'], bool(p['error'])) for p in plugs])
    for p in plugs:
        if not p["error"]:
            pane.run_plugin(p); await pilot.pause(1.5)
    L = log(); print(L[-900:])
    if "✓ done" not in L or "customers" not in L: fails.append("plugin run")
    print("markdown plugin wrote:", "## customers" in app.editor.text)
    if "## customers" not in app.editor.text: fails.append("md plugin")
    shot(app, "SC")
    print("FAILS", fails)
asyncio.run(start(go, size=(170,50)))
