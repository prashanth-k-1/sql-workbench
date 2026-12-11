from common import *
import json
async def main():
    # a second profile to see multiple tiles
    d = cx.load(); p = cx.new_profile("Practice over socket"); p["method"]="socket"; p["description"]="Same server, through /tmp/mysql.sock"
    try:   # the server's real socket file (Homebrew: /tmp/mysql.sock, Ubuntu: /var/run/mysqld/mysqld.sock)
        import pymysql; c = pymysql.connect(host="127.0.0.1", user="root", password=""); cur = c.cursor()
        cur.execute("SELECT @@socket"); sockpath = cur.fetchone()[0]; c.close()
        p["socket"] = sockpath
        for q in d["profiles"]:            # older socket profiles saved in the test data, too
            if q.get("method") == "socket": q["socket"] = sockpath
    except Exception as e:
        print("socket lookup:", e)
    d["profiles"].append(p); bad = cx.new_profile("Broken (wrong port)"); bad["port"]=3399; bad["connect_timeout"]=2; d["profiles"].append(bad); cx.save(d)
    (S/"root").mkdir(exist_ok=True)
    dbx.use(cx.load()["profiles"][0])
    app = sql_app.SqlPractice(S/"root", "", None, show_home=True)
    fails=[]
    async with app.run_test(size=(150,40)) as pilot:
        await pilot.pause(0.8)
        from home import HomeScreen, Tile
        scr = app.screen
        if not isinstance(scr, HomeScreen): fails.append("home not shown "+type(scr).__name__)
        tiles = list(scr.query(Tile)); print("tiles", [t.profile['name'] for t in tiles])
        shot(app,"H1")
        await pilot.press("right"); await pilot.press("right"); await pilot.pause(0.2)
        print("focused", app.focused.profile["name"])
        await pilot.press("enter"); await pilot.pause(3.5)
        t=[x for x in scr.query(Tile) if "Broken" in x.profile["name"]][0]; print("note", t.note, "|", t.render().plain[-60:], t.size, t.outer_size, t.styles.height, t.styles.padding, t.styles.border)
        shot(app,"H2")
        if not isinstance(app.screen, HomeScreen): fails.append("bad conn left home")
        sock=[x for x in scr.query(Tile) if x.profile["method"]=="socket"][0]; sock.focus(); await pilot.pause(0.1)
        await pilot.press("enter"); await pilot.pause(2.5)
        print("screen now", type(app.screen).__name__, dbx.ACTIVE["name"], "| socket", sock.profile.get("socket"), "| note", sock.note)
        if dbx.ACTIVE["method"]!="socket": fails.append("socket profile not active")
        await pilot.pause(0.5)
        shot(app,"H3")
        # reopen with click on t-conn
        if isinstance(app.screen, HomeScreen):
            print("FAILS", fails + ["socket connect stayed on home"]); return
        await pilot.click("#t-conn"); await pilot.pause(0.5)
        print("after click", type(app.screen).__name__)
        if not isinstance(app.screen, HomeScreen): fails.append("t-conn click didn't open home")
        await pilot.press("d"); await pilot.pause(0.5)
        print("tiles now", len(list(app.screen.query(Tile))))
        await pilot.press("escape"); await pilot.pause(0.3)
        print("after esc", type(app.screen).__name__)
    print("FAILS", fails)
asyncio.run(main())
