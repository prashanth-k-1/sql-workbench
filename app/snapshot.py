"""Snapshots: a quick saved copy of one database, to try risky things and go back afterwards.

A snapshot is a mysqldump file in ~/.config/sql-practice/snapshots/<connection>/<database>/.
Restoring empties the database and loads the file back, so the database looks exactly like the moment of
the snapshot (tables, rows, views, routines, triggers)."""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

import backup
import db

from paths import DATA
ROOT = DATA / "snapshots"
KEEP = 20          # per database; the oldest are removed


def folder(database: str) -> Path:
    conn = re.sub(r"[^\w.-]+", "_", str(db.ACTIVE.get("id") or db.ACTIVE.get("name") or "conn"))
    return ROOT / conn / database


def take(database: str, label: str = "") -> Path:
    d = folder(database)
    d.mkdir(parents=True, exist_ok=True)
    tag = re.sub(r"[^\w-]+", "-", label).strip("-")[:40]
    path = d / (time.strftime("%Y-%m-%d_%H%M%S") + (f"__{tag}" if tag else "") + ".sql")
    argv, tmp = db.cli("mysqldump")
    try:
        args = backup.dump_args("both", routines=True, events=False, triggers=True, create_db=False)
        with open(path, "w") as f:
            p = subprocess.run(argv + args + [database], stdout=f, stderr=subprocess.PIPE, text=True, timeout=600)
    finally:
        os.unlink(tmp)
    if p.returncode:
        path.unlink(missing_ok=True)
        err = "\n".join(ln for ln in p.stderr.splitlines() if "Using a password" not in ln)
        raise RuntimeError(err.strip()[:300] or "mysqldump failed")
    for old in sorted(d.glob("*.sql"))[:-KEEP]:
        old.unlink(missing_ok=True)
    return path


def snapshots(database: str | None = None) -> list[tuple[str, Path]]:
    """[(database, file)] newest first."""
    base = folder(database or "x").parent
    if not base.exists():
        return []
    out = []
    for d in base.iterdir():
        if d.is_dir() and (database is None or d.name == database):
            out += [(d.name, f) for f in d.glob("*.sql")]
    return sorted(out, key=lambda x: x[1].name, reverse=True)


def describe(path: Path) -> str:
    stamp, _, label = path.stem.partition("__")
    try:
        t = time.strftime("%d %b %H:%M:%S", time.strptime(stamp, "%Y-%m-%d_%H%M%S"))
    except ValueError:
        t = stamp
    size = backup.human(path.stat().st_size)
    return f"{t}" + (f"  · {label.replace('-', ' ')}" if label else "") + f"  · {size}"


def restore(database: str, path: Path) -> None:
    """Empty the database, then load the snapshot back into it."""
    _, rows = db.query("SELECT DEFAULT_CHARACTER_SET_NAME, DEFAULT_COLLATION_NAME FROM information_schema.SCHEMATA "
                       "WHERE SCHEMA_NAME=%s", (database,))
    cs, coll = rows[0] if rows else ("utf8mb4", "utf8mb4_0900_ai_ci")
    db.execute(f"DROP DATABASE IF EXISTS {db.q(database)}")
    db.execute(f"CREATE DATABASE {db.q(database)} CHARACTER SET {cs} COLLATE {coll}")
    argv, tmp = db.cli("mysql")
    try:
        with open(path) as f:
            p = subprocess.run(argv + [database], stdin=f, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL,
                               text=True, timeout=1200)
    finally:
        os.unlink(tmp)
    if p.returncode:
        err = "\n".join(ln for ln in p.stderr.splitlines() if "Using a password" not in ln)
        raise RuntimeError(err.strip()[:300] or "restore failed")


def delete(path: Path) -> None:
    path.unlink(missing_ok=True)


# ---- which statements deserve a warning ----

def _plain(stmt: str) -> str:
    s = re.sub(r"(--[^\n]*|#[^\n]*|/\*.*?\*/)", " ", stmt, flags=re.S)
    s = re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "''", s)     # ignore words inside text values
    return " ".join(s.split()).upper()


def danger(stmt: str) -> str | None:
    """A short reason when a statement deletes or changes a lot at once."""
    s = _plain(stmt)
    if re.match(r"DELETE\b", s) and not re.search(r"\bWHERE\b", s) and not re.search(r"\bLIMIT\b", s):
        return "DELETE without WHERE — removes EVERY row of the table"
    if re.match(r"UPDATE\b", s) and not re.search(r"\bWHERE\b", s) and not re.search(r"\bLIMIT\b", s):
        return "UPDATE without WHERE — changes EVERY row of the table"
    if re.match(r"TRUNCATE\b", s):
        return "TRUNCATE — empties the whole table"
    if re.match(r"DROP\s+(DATABASE|SCHEMA)\b", s):
        return "DROP DATABASE — deletes the database and all its tables"
    if re.match(r"DROP\s+(TEMPORARY\s+)?TABLE\b", s) and not re.match(r"DROP\s+TEMPORARY", s):
        return "DROP TABLE — deletes the table and all its rows"
    return None


# ---- the 🛟 Snapshots screen ----

def open_menu(app) -> None:
    from editor_tools import PickScreen
    import engines
    if not engines.is_mysql(db.ACTIVE):
        app.notify("Snapshots work on MySQL connections", severity="warning")
        return
    items = []
    if app.db:
        items.append(("take", f"📸 Take a snapshot of {app.db} now"))
    snaps = snapshots(None)
    for i, (dbname, path) in enumerate(snaps[:40]):
        items.append((f"s{i}", f"🛟 {dbname:<16} {describe(path)}"))
    if not snaps:
        items.append(("none", "   (no snapshots yet — one is offered before risky statements, or take one above)"))
    items.append(("close", "✕ Close"))

    def picked(k) -> None:
        if k == "take":
            run(app, lambda: take(app.db, "manual"), f"📸 Snapshot of {app.db} saved")
        elif k and k.startswith("s"):
            dbname, path = snaps[int(k[1:])]
            one(app, dbname, path)
    app.push_screen(PickScreen("Snapshots — saved copies of a database you can go back to", items), picked)


def one(app, dbname: str, path: Path) -> None:
    from editor_tools import PickScreen
    from workbench import ConfirmScreen

    def picked(k) -> None:
        if k == "restore":
            def sure(ok) -> None:
                if ok:
                    run(app, lambda: restore(dbname, path), f"🛟 {dbname} is back to {describe(path).split('  ·')[0]}",
                        refresh=True)
            app.push_screen(ConfirmScreen(f"Restore {dbname}?",
                                          f"{dbname} will be emptied and loaded from the snapshot of "
                                          f"{describe(path)}. Everything changed since then is lost "
                                          f"(tip: take a snapshot of now first).", "Restore", danger=True), sure)
        elif k == "delete":
            delete(path)
            app.notify("Snapshot deleted")
            open_menu(app)
        elif k == "back":
            open_menu(app)
    app.push_screen(PickScreen(f"{dbname} · {describe(path)}",
                               [("restore", f"↶ Restore {dbname} to this moment"),
                                ("delete", "🗑 Delete this snapshot"), ("back", "← Back")]), picked)


def run(app, job, done: str, refresh: bool = False) -> None:
    def work() -> None:
        try:
            job()
        except Exception as e:
            app.call_from_thread(app.notify, f"✗ {e}", severity="error", timeout=12)
            return
        app.call_from_thread(app.notify, done)
        if refresh:
            app.call_from_thread(app.refresh_db_tree)
    app.notify("⏳ Working…", timeout=2)
    app.run_worker(work, thread=True, exclusive=False, group="snapshot")
