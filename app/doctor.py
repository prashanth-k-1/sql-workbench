"""`sql --doctor`: checks everything sql needs and says how to fix what's missing."""

from __future__ import annotations

import importlib
import os
import platform
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import paths  # noqa: E402

G, Y, R, D, B, X = "\033[32m", "\033[33m", "\033[31m", "\033[2m", "\033[1m", "\033[0m"
problems = 0


def ok(msg: str, _fix: str = "") -> None:
    print(f"  {G}✓{X} {msg}")


def warn(msg: str, fix: str = "") -> None:
    print(f"  {Y}!{X} {msg}" + (f"\n      {D}fix: {fix}{X}" if fix else ""))


def bad(msg: str, fix: str = "") -> None:
    global problems
    problems += 1
    print(f"  {R}✗{X} {msg}" + (f"\n      {D}fix: {fix}{X}" if fix else ""))


def main() -> int:
    print(f"\n{B}sql doctor{X}\n")
    print(f"{B}System{X}")
    linux = sys.platform.startswith("linux")
    if linux:
        try:
            osname = platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
        except Exception:
            osname = "Linux"
        ok(f"{osname} · {platform.machine()}")
    else:
        ok(f"macOS {platform.mac_ver()[0] or platform.system()} · {platform.machine()}")
    pkg = ("sudo apt install " if shutil.which("apt-get") else "sudo dnf install " if shutil.which("dnf") else
           "sudo pacman -S ") if linux else "brew install "
    v = sys.version_info
    (ok if v >= (3, 10) else bad)(f"Python {v.major}.{v.minor}.{v.micro}", "run the installer again")
    ok(f"Your data folder: {paths.DATA}")

    print(f"\n{B}Python libraries{X}")
    for mod, what, need in [("textual", "screen UI", True), ("pymysql", "MySQL", True),
                            ("psycopg", "PostgreSQL", False), ("pymssql", "SQL Server", False),
                            ("keyring", "saved passwords (Keychain)", False),
                            ("tree_sitter_sql", "SQL colours", False), ("cryptography", "MySQL password login", False)]:
        try:
            m = importlib.import_module(mod)
            ok(f"{what}: {mod} {getattr(m, '__version__', '')}".rstrip())
        except Exception:
            (bad if need else warn)(f"{what}: {mod} missing", "sql --update")

    print(f"\n{B}Tools{X}")
    client = "default-mysql-client" if linux else "mysql-client"
    rsvg = ("librsvg2-bin" if shutil.which("apt-get") else "librsvg2-tools" if shutil.which("dnf") else "librsvg") \
        if linux else "librsvg"
    for name, what, fix in [("mysql", "MySQL client (snapshots, import, backups)", pkg + client),
                            ("mysqldump", "MySQL dump (snapshots, export)", pkg + client),
                            ("rsvg-convert", "PNG/PDF diagrams (optional)", pkg + rsvg)]:
        found = paths.tool(name)
        if shutil.which(found):
            ok(f"{what}: {found}")
        else:
            warn(f"{what}: not found", fix)

    print(f"\n{B}MySQL server on this {'computer' if linux else 'Mac'}{X}")
    try:
        import getpass
        import pymysql
        who = getpass.getuser() if linux else "root"
        c = pymysql.connect(host="127.0.0.1", port=3306, user=who, password="", connect_timeout=3)
        with c.cursor() as cur:
            cur.execute("SELECT VERSION()")
            ok(f"running, version {cur.fetchone()[0]} ({who}, no password)")
        c.close()
    except Exception as e:
        code = getattr(e, "args", [None])[0]
        if code == 1045:
            ok("running (root has a password — sql asks for it when you connect)")
        elif code in (2003, 2002):
            start = "sudo systemctl start mysql" if linux else "brew services start mysql"
            if shutil.which(str(paths.BREW / "bin/mysqld")) or shutil.which("mysqld") or shutil.which("mariadbd"):
                bad("installed but not running", start)
            else:
                warn("not installed — sql still works with SQLite (practice mode too) or a remote server",
                     "run the installer again" if linux else "brew install mysql && brew services start mysql")
        else:
            warn(f"couldn't check: {e}")

    print(f"\n{B}Terminal{X}")
    term = os.environ.get("TERM_PROGRAM", "unknown")
    ok(f"{term} · {shutil.get_terminal_size().columns}×{shutil.get_terminal_size().lines}")
    app = Path.home() / "Applications/SQL.app"
    if linux:
        pass                                    # SQL.app is Mac-only
    elif term == "SQLApp":
        ok("running inside SQL.app (hand pointer, ⌘ shortcuts and ⌘+/⌘− zoom all work)")
    elif app.exists():
        ok(f"SQL.app is installed ({app}) — open it from Launchpad/Spotlight, or run: sql --app")
    else:
        warn("SQL.app (sql's own window) isn't installed", "run the installer again")
    if shutil.get_terminal_size().columns < 100:
        warn("window is narrow — make it wider (or ⌘−) so every button fits")

    print()
    if problems:
        print(f"{R}{problems} problem(s).{X} Fix them, or run the installer again.\n")
    else:
        print(f"{G}All good.{X} Type {B}sql{X} to start.\n")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
