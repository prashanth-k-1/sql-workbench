from common import *
from results import ResultPane
async def go(app, pilot):
    fails=[]
    app.open_data_search("zz_feat"); await pilot.pause(0.8)
    p = app.query_one("#datasearch-pane")
    async def search(text, mode="contains"):
        p.query_one("#ds-text").value = text; p.query_one("#ds-mode").value = mode
        p.query_one("#ds-go").press()
        for _ in range(30):
            await pilot.pause(0.2)
            if not p.query_one("#ds-go").disabled: break
        g = p.query_one("#ds-grid"); return [g.get_row_at(i) for i in range(g.row_count)], str(p.query_one("#ds-status").render())
    rows, st = await search("hyd"); print("hyd:", rows, st)
    if not any(r[1]=="customers" and r[2]=="city" for r in rows): fails.append("contains")
    rows, st = await search("Ravi", "exact"); print("Ravi exact:", rows)
    rows, st = await search("^S", "regexp"); print("^S regexp:", [(r[1],r[2],r[4]) for r in rows])
    rows, st = await search("2"); print("number 2:", [(r[1],r[2],r[3]) for r in rows][:6])
    rows, st = await search("(", "regexp"); print("bad regexp:", st)
    rows, st = await search("%_"); print("literal %_:", len(rows), st)
    rows, st = await search("Hyd"); shot(app, "DS")
    g = p.query_one("#ds-grid"); g.focus(); g.move_cursor(row=0); await pilot.press("enter"); await pilot.pause(1.2)
    rp = list(app.query(ResultPane)); print("open hit ->", rp[-1].stmt if rp else None, rp[-1].nrows() if rp else None)
    if not rp or rp[-1].nrows()!=1: fails.append("open hit")
    print("FAILS", fails)
asyncio.run(start(go, size=(180,50)))
