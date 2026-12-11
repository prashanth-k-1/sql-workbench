from common import *
import windows, json, copy, subprocess
fails=[]
for k in ("terminal","iterm","ghostty","wezterm","kitty"):
    a = windows.launch_args("abc 'x", "/tmp/my dir", k); print(k, a[:3], "…")
    import shutil
    if not shutil.which("osacompile"):
        continue                                       # macOS only
    if k == "terminal" or (k == "iterm" and Path("/Applications/iTerm.app").exists()):   # iTerm's words only compile when iTerm is installed
        r = subprocess.run(["osacompile","-o",str(S/"x.scpt")] + sum([["-e", a[i+1]] for i,v in enumerate(a) if v=="-e"], []), capture_output=True, text=True)
        print("  compiles:", r.returncode == 0, r.stderr.strip()[:100])
        if r.returncode: fails.append("osa "+k)
print("current terminal:", windows.terminal())
# second profile (same local server, different name) in the scratch store
data = json.load(open(S/"connections.json"))
p2 = copy.deepcopy(data["profiles"][0]); p2["id"] = "second"; p2["name"] = "Second window test"; p2["schema"] = "zz_feat"
data["profiles"].append(p2); json.dump(data, open(S/"connections.json","w"))
async def go(app, pilot):
    await pilot.pause(2.0)
    print("screen:", type(app.screen).__name__, "active:", dbx.ACTIVE["name"], "db:", app.db)
    if dbx.ACTIVE["name"] != "Second window test": fails.append("auto connect")
    shot(app, "WIN")
async def main():
    (S/"root").mkdir(exist_ok=True)
    dbx.use(cx.load()["profiles"][0])
    app = sql_app.SqlPractice(S/"root", "", None, show_home=True); app.auto_connect = "second"
    async with app.run_test(size=(170,50)) as pilot: await go(app, pilot)
asyncio.run(main())
print("FAILS", fails)
