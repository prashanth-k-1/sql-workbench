from common import *
import er_export, subprocess, os
from workbench import ERPane
opened = []
real = subprocess.run
def fake(args, *a, **k):
    if args and args[0] == "open":
        opened.append(args[1]); return subprocess.CompletedProcess(args, 0, "", "")
    return real(args, *a, **k)
er_export.subprocess.run = fake
async def go(app, pilot):
    await app._open_pane(ERPane("zz_feat")); await pilot.pause(1.0)
    await pilot.click("#er-picture"); await pilot.pause(1.5)
    print("opened:", opened, [os.path.getsize(p) for p in opened])
    print("FAILS", [] if opened and opened[0].endswith(".pdf") and os.path.getsize(opened[0]) > 1000 else ["picture"])
asyncio.run(start(go, size=(180, 50)))
