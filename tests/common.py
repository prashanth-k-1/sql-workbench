"""Shared set-up for the sql test cases (run them with tests/run.sh).

Each case runs the real app headless (Textual's test pilot) against a MySQL server and a throw-away
folder: nothing touches your own connections, history, settings or files.
"""
import sys, asyncio, os
from pathlib import Path

S = Path(os.environ["SQL_TEST_WORK"])                     # scratch folder made by run.sh
APP = Path(os.environ["SQL_TEST_APP"])                     # the app/ folder under test
os.environ.setdefault("SQL_PRACTICE_HOME", str(S / "home"))   # app data goes here, not ~/.config
sys.path.insert(0, str(APP))

import prefs  # noqa: E402
prefs.FILE = S/"prefs.json"; prefs._cache = None
import connections as cx  # noqa: E402
cx.STORE = S/"connections.json"
cx.clear_password = lambda pid: None                       # never touch the real Keychain
import editor_tools as et  # noqa: E402
et.HISTORY = S/"history.jsonl"; et.SNIPPETS = S/"snippets.json"
import db as dbx, sql_app  # noqa: E402,E401
import snapshot, snippets  # noqa: E402,E401
snapshot.ROOT = S/"snapshots"; snippets.FILE = S/"snippets.json"
from textual.widgets import Input, Select, Static, Button, TabbedContent, DataTable  # noqa: E402,F401


def shot(app, name):
    app.save_screenshot(str(S/f"{name}.svg"))


def outtext(app):
    return [l.text for l in app.out.lines]


async def start(pilot_cb, size=(170, 50), body="SELECT 1;\n"):
    (S/"root").mkdir(exist_ok=True)
    f = S/"root"/"t.sql"; f.write_text(body)
    dbx.use(cx.load()["profiles"][0])
    app = sql_app.SqlPractice(S/"root", "zz_feat", f)
    async with app.run_test(size=size) as pilot:
        await pilot.pause(0.5)
        await pilot_cb(app, pilot)
