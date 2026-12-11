from common import *
from serverlogs import LogsPane
async def go(app, pilot):
    orig = dbx.query("SELECT @@slow_query_log, @@long_query_time, @@general_log, @@log_output")[1][0]; print("orig:", orig)
    await app._open_pane(LogsPane()); await pilot.pause(0.8); p = app.query_one(LogsPane)
    lines = [l.text for l in p.query_one("#lg-text").lines]; print("error log lines:", len(lines), "| path:", p.path[-40:])
    p.query_one("#lg-level").value = "warn"; await pilot.pause(0.4)
    print("warn-only lines:", len(p.query_one("#lg-text").lines), all(("[ERROR]" in l.text or "[Warning]" in l.text or "nothing" in l.text) for l in p.query_one("#lg-text").lines))
    p.query_one("#lg-kind").value = "slow"; await pilot.pause(0.5)
    print("slow state:", str(p.query_one("#lg-state").render())[:60], "| btn:", p.query_one("#lg-toggle").label)
    p.query_one("#lg-lqt").value = "0.2"; p.query_one("#lg-lqt-set").press(); await pilot.pause(0.2)
    p.query_one("#lg-toggle").press(); await pilot.pause(0.5)
    print("slow on:", dbx.query("SELECT @@slow_query_log, @@long_query_time")[1][0], "follow:", p.query_one("#lg-follow").value)
    dbx.query("SELECT SLEEP(0.4), 'zz_slow_marker'")
    await pilot.pause(2.6)
    txt = [l.text for l in p.query_one("#lg-text").lines]; print("slow log shows marker:", any("zz_slow_marker" in t for t in txt))
    p.query_one("#lg-filter").value = "zz_slow_marker"; await pilot.pause(0.4); print("filtered:", len(p.query_one("#lg-text").lines))
    shot(app, "l1")
    p.query_one("#lg-filter").value = ""
    p.query_one("#lg-toggle").press(); await pilot.pause(0.3)
    p.query_one("#lg-kind").value = "general"; await pilot.pause(0.4); p.query_one("#lg-toggle").press(); await pilot.pause(0.3)
    dbx.query("SELECT 'zz_general_marker'"); await pilot.pause(2.5)
    print("general shows marker:", any("zz_general_marker" in l.text for l in p.query_one("#lg-text").lines))
    p.query_one("#lg-toggle").press(); await pilot.pause(0.3)
    dbx.execute("SET GLOBAL long_query_time = %s", (orig[1],))
    print("restored:", dbx.query("SELECT @@slow_query_log, @@long_query_time, @@general_log, @@log_output")[1][0])
    # server page button opens it
    await app.run_action("close_tab"); await pilot.pause(0.3)
asyncio.run(start(go, size=(170, 50)))
