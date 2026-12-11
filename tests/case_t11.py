from common import *
import pymysql, secrets
from workbench import ServerPane
from accounts import limits_of, roles_of
U = "zz_student2"; PW = "t-" + secrets.token_hex(6)
async def go(app, pilot):
    dbx.execute(f"DROP USER IF EXISTS '{U}'@'localhost'"); dbx.execute("DROP ROLE IF EXISTS zz_reader")
    dbx.execute(f"CREATE USER '{U}'@'localhost' IDENTIFIED BY %s", (PW,))
    await app._open_pane(ServerPane()); await pilot.pause(1); sp = app.query_one(ServerPane)
    def pick(name):
        g = sp.query_one("#srv-users")
        g.move_cursor(row=[u["user"] for u in sp.user_rows].index(name))
    # new role
    sp.query_one("#u-newrole").press(); await pilot.pause(0.3)
    app.screen.query_one("#n-name").value = "zz_reader"; app.screen.query_one("#n-ok").press(); await pilot.pause(0.6)
    print("rows:", [(u["user"], u["role"]) for u in sp.user_rows])
    # give role access: SELECT on zz_feat
    pick("zz_reader"); sp.query_one("#u-access").press(); await pilot.pause(0.4)
    scr = app.screen; print("access screen:", type(scr).__name__)
    ids = [w.id for w in scr.query("Select")]; print("access selects:", ids)
    await pilot.press("escape"); await pilot.pause(0.2)
    dbx.execute("GRANT SELECT ON zz_feat.* TO 'zz_reader'")
    # role password/lock refused
    pick("zz_reader"); sp.query_one("#u-pw").press(); await pilot.pause(0.2); print("pw on role:", str(sp.query_one("#u-status").render())[:60])
    # assign role
    sp.load_users(); pick(U); sp.query_one("#u-roles").press(); await pilot.pause(0.4); scr = app.screen
    scr.query_one("#r-list").select_all(); scr.query_one("#r-ok").press(); await pilot.pause(0.6)
    print("roles of user:", roles_of(U, "localhost")); print("status:", str(sp.query_one("#u-status").render()).replace("\n"," | ")[:200])
    c = pymysql.connect(host="127.0.0.1", user=U, password=PW, database="zz_feat"); cur = c.cursor()
    cur.execute("SELECT COUNT(*) FROM customers"); print("user reads via role:", cur.fetchone()); 
    try: cur.execute("DELETE FROM customers"); print("delete allowed?!")
    except pymysql.err.MySQLError as e: print("delete refused:", e.args[0])
    c.close()
    # limits
    pick(U); sp.query_one("#u-limits").press(); await pilot.pause(0.4); scr = app.screen
    scr.query_one("#l-muc").value = "1"; scr.query_one("#l-exp").value = "days"; scr.query_one("#l-days").value = "30"
    scr.query_one("#l-att").value = "3"; scr.query_one("#l-lockd").value = "1"; await pilot.pause(0.2)
    print("limits sql:", scr.statements()); shot(app, "11-limits")
    scr.query_one("#l-ok").press(); await pilot.pause(0.6)
    print("limits now:", limits_of(U, "localhost"))
    c1 = pymysql.connect(host="127.0.0.1", user=U, password=PW)
    try: pymysql.connect(host="127.0.0.1", user=U, password=PW); print("2nd connection allowed?!")
    except pymysql.err.MySQLError as e: print("2nd connection refused:", e.args[0], e.args[1][:60])
    c1.close()
    for i in range(3):
        try: pymysql.connect(host="127.0.0.1", user=U, password="wrong")
        except pymysql.err.MySQLError as e: last = e.args
    print("after 3 wrong:", last[0], last[1][:70])
    pick("root"); sp.query_one("#u-limits").press(); await pilot.pause(0.2); print("root limits:", str(sp.query_one("#u-status").render())[:60])
    sp.load_users(); await pilot.pause(0.3); shot(app, "11-users")
    dbx.execute(f"DROP USER '{U}'@'localhost'"); dbx.execute("DROP ROLE zz_reader")
    print("cleaned:", [u for u in ("zz_student2","zz_reader") if u in [x["user"] for x in dbx.users()]])
asyncio.run(start(go, size=(170, 55)))
