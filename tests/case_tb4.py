from common import *
async def go(app, pilot):
    for q in ("SELECT 1 AS first;", "SELECT 2 AS second;", "SELECT 3 AS third;"):
        app.editor.text = q+"\n"; app.action_run(); await pilot.pause(0.9)
    app.editor.text = "\n"; app.editor.move_cursor((0,0))
    seq=[]
    for k in ("alt+up","alt+up","alt+up","alt+down"):
        await pilot.press(k); await pilot.pause(0.2); seq.append(app.editor.text.strip())
    print(seq)
    print("FAILS", [] if seq==["SELECT 3 AS third;","SELECT 2 AS second;","SELECT 1 AS first;","SELECT 2 AS second;"] else ["order"])
asyncio.run(start(go))
