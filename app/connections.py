"""Saved MySQL connections (like MySQL Workbench's connection setup).

Profiles live in ~/.config/sql-practice/connections.json (no passwords).
Passwords live in the macOS Keychain under the service "SQL Practice".
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import socket
import ssl as _ssl
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from paths import DATA as HERE
from paths import BREW
STORE = HERE / "connections.json"
KEYCHAIN_SERVICE = "SQL Practice"
MY_CNF = os.path.expanduser("~/.my.cnf")

METHODS = {
    "tcp": "Standard (TCP/IP)",
    "socket": "Local socket file",
    "ssh": "Standard TCP/IP over SSH",
}
SSL_MODES = {
    "preferred": "If available",
    "required": "Require",
    "verify_ca": "Require and verify CA",
    "verify_identity": "Require and verify identity",
    "disabled": "No",
}

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


LINUX = sys.platform.startswith("linux")


def default_profile() -> dict:
    # Linux MySQL lets root in only through sudo, so the installer makes an account named after you
    user = getpass.getuser() if LINUX else "root"
    mgmt = (dict(kind="custom", start="sudo systemctl start mysql", stop="sudo systemctl stop mysql",
                 restart="sudo systemctl restart mysql", config_file="/etc/mysql/my.cnf", error_log="")
            if LINUX else
            dict(kind="homebrew", start="brew services start mysql", stop="brew services stop mysql",
                 restart="brew services restart mysql", config_file=str(BREW / "etc/my.cnf"), error_log=""))
    return dict(
        id="local", name="Local MySQL (this computer)" if LINUX else "Local MySQL (this Mac)", description="",
        method="tcp", host="127.0.0.1", port=3306,
        socket="/var/run/mysqld/mysqld.sock" if LINUX else "/tmp/mysql.sock", user=user, schema="",
        ssh_host="", ssh_port=22, ssh_user="", ssh_key="",
        ssl_mode="preferred", ssl_ca="", ssl_cert="", ssl_key="",
        compress=False, connect_timeout=10, read_timeout=60, sql_mode="", init_command="",
        charset="utf8mb4", local_infile=False,
        mgmt=mgmt,
    )


def new_profile(name: str = "New connection") -> dict:
    p = default_profile()
    p.update(id=uuid.uuid4().hex[:10], name=name)
    return p


# ---------------- storage ----------------

def load() -> dict:
    """{'default': id, 'profiles': [...]}"""
    if STORE.exists():
        try:
            data = json.loads(STORE.read_text())
            if isinstance(data.get("profiles"), list):   # an empty list is allowed: every connection deleted
                for p in data["profiles"]:  # fill fields added later
                    base = default_profile()
                    base["mgmt"].update(p.get("mgmt") or {})
                    p["mgmt"] = base["mgmt"]
                    for k, v in base.items():
                        p.setdefault(k, v)
                return data
        except (OSError, ValueError):
            pass
    return {"default": "local", "profiles": [default_profile()]}


def save(data: dict) -> None:
    STORE.write_text(json.dumps(data, indent=2))


def find(data: dict, pid: str) -> dict | None:
    return next((p for p in data["profiles"] if p["id"] == pid), None)


# ---------------- keychain ----------------

def get_password(pid: str) -> str | None:
    try:
        import keyring
        return keyring.get_password(KEYCHAIN_SERVICE, pid)
    except Exception:
        return None


def set_password(pid: str, pw: str) -> None:
    import keyring
    keyring.set_password(KEYCHAIN_SERVICE, pid, pw)


def clear_password(pid: str) -> None:
    try:
        import keyring
        keyring.delete_password(KEYCHAIN_SERVICE, pid)
    except Exception:
        pass


# ---------------- SSH tunnel ----------------

_tunnels: dict[str, tuple[subprocess.Popen, int]] = {}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def tunnel_port(p: dict) -> int:
    """Start (or reuse) `ssh -L` for an SSH profile; return the local port."""
    key = p["id"]
    if key in _tunnels and _tunnels[key][0].poll() is None:
        return _tunnels[key][1]
    if not p.get("ssh_host") or not p.get("ssh_user"):
        raise ConnectionError("SSH hostname and SSH username are needed for this method.")
    lport = _free_port()
    cmd = ["ssh", "-N", "-L", f"127.0.0.1:{lport}:{p['host'] or '127.0.0.1'}:{int(p['port'] or 3306)}",
           "-p", str(int(p.get("ssh_port") or 22)),
           "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
           "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=10"]
    if p.get("ssh_key"):
        cmd += ["-i", os.path.expanduser(p["ssh_key"])]
    cmd.append(f"{p['ssh_user']}@{p['ssh_host']}")
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    for _ in range(100):
        if proc.poll() is not None:
            err = (proc.stderr.read() or "").strip()
            raise ConnectionError(f"SSH failed: {err or 'exit code ' + str(proc.returncode)}")
        try:
            with socket.create_connection(("127.0.0.1", lport), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    else:
        proc.terminate()
        raise ConnectionError("SSH tunnel did not open within 10 seconds.")
    _tunnels[key] = (proc, lport)
    return lport


def close_tunnels() -> None:
    for proc, _ in _tunnels.values():
        if proc.poll() is None:
            proc.terminate()
    _tunnels.clear()


# ---------------- connecting ----------------

def is_local(p: dict) -> bool:
    return p["method"] == "socket" or (p["method"] == "tcp" and p["host"] in LOCAL_HOSTS)


def pymysql_kwargs(p: dict, password: str | None = None, database: str | None = None) -> dict:
    """Keyword arguments for pymysql.connect() for profile p."""
    pw = password if password is not None else (get_password(p["id"]) or "")
    kw: dict = dict(user=p["user"], password=pw, database=database, autocommit=True,
                    charset=p.get("charset") or "utf8mb4",
                    connect_timeout=int(p.get("connect_timeout") or 10),
                    read_timeout=int(p.get("read_timeout") or 0) or None,
                    local_infile=bool(p.get("local_infile")),
                    program_name="sql-practice")
    if p.get("sql_mode"):
        kw["sql_mode"] = p["sql_mode"]
    if p.get("init_command"):
        kw["init_command"] = p["init_command"]
    if p["method"] == "socket":
        kw["unix_socket"] = os.path.expanduser(p.get("socket") or "/tmp/mysql.sock")
    elif p["method"] == "ssh":
        kw["host"], kw["port"] = "127.0.0.1", tunnel_port(p)
    else:
        kw["host"], kw["port"] = p["host"] or "127.0.0.1", int(p["port"] or 3306)
    mode = p.get("ssl_mode", "preferred")
    if mode == "disabled" or p["method"] == "socket":
        kw["ssl_disabled"] = True
    else:
        s: dict = {"check_hostname": mode == "verify_identity",
                   "verify_mode": _ssl.CERT_REQUIRED if mode in ("verify_ca", "verify_identity") else _ssl.CERT_NONE}
        for k in ("ca", "cert", "key"):
            if p.get(f"ssl_{k}"):
                s[k] = os.path.expanduser(p[f"ssl_{k}"])
        kw["ssl"] = s
    if not pw and os.path.exists(MY_CNF) and p["user"] == "root" and is_local(p):
        kw["read_default_file"] = MY_CNF  # root password remembered in ~/.my.cnf
    return kw


def cli_defaults_file(p: dict, password: str | None = None) -> str:
    """Write a private temp options file for mysql/mysqldump; return its path.
    The password never goes on the command line."""
    pw = password if password is not None else (get_password(p["id"]) or "")
    lines = ["[client]", f"user={p['user']}"]
    if pw:
        lines.append(f'password="{pw}"')
    elif not (p["user"] == "root" and is_local(p)):
        lines.append("password=")  # don't fall back to root's ~/.my.cnf password
    if p["method"] == "socket":
        lines.append(f"socket={os.path.expanduser(p.get('socket') or '/tmp/mysql.sock')}")
        lines.append("protocol=SOCKET")
    else:
        port = tunnel_port(p) if p["method"] == "ssh" else int(p["port"] or 3306)
        host = "127.0.0.1" if p["method"] == "ssh" else (p["host"] or "127.0.0.1")
        lines += [f"host={host}", f"port={port}", "protocol=TCP"]
        mode = p.get("ssl_mode", "preferred")
        lines.append("ssl-mode=" + {"preferred": "PREFERRED", "required": "REQUIRED", "verify_ca": "VERIFY_CA",
                                    "verify_identity": "VERIFY_IDENTITY", "disabled": "DISABLED"}[mode])
        for k in ("ca", "cert", "key"):
            if p.get(f"ssl_{k}"):
                lines.append(f"ssl-{k}={os.path.expanduser(p[f'ssl_{k}'])}")
    if p.get("compress"):
        lines.append("compress")
    lines.append(f"default-character-set={p.get('charset') or 'utf8mb4'}")
    # options below are understood by the mysql client only; mysqldump refuses them under [client]
    lines += ["", "[mysql]", f"connect-timeout={int(p.get('connect_timeout') or 10)}"]
    if p.get("local_infile"):
        lines.append("local-infile=1")
    init = "; ".join(x for x in [f"SET SESSION sql_mode='{p['sql_mode']}'" if p.get("sql_mode") else "",
                                 p.get("init_command") or ""] if x)
    if init:
        lines.append(f'init-command="{init}"')
    fd, path = tempfile.mkstemp(prefix="sqlpractice-", suffix=".cnf")
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(path, 0o600)
    return path


def cli(p: dict, program: str = "mysql") -> tuple[list[str], str]:
    """(argv start, temp file to delete afterwards) for mysql / mysqldump."""
    path = cli_defaults_file(p)
    return [program, f"--defaults-extra-file={path}"], path


def test(p: dict, password: str | None = None) -> tuple[bool, str]:
    """Try to connect; return (ok, human-readable report)."""
    if (p.get("engine") or "mysql") != "mysql":
        import engines
        return engines.test(p, password)
    import pymysql
    t0 = time.time()
    gone = ""
    try:
        try:
            c = open_connection(p, password, p.get("schema") or None)
        except pymysql.err.MySQLError as e:
            if not (e.args and e.args[0] == 1049 and p.get("schema")):
                raise
            gone = p["schema"]                      # the default schema was dropped: connect without it
            c = open_connection(p, password, None)
    except Exception as e:
        msg = e.args[1] if isinstance(e, pymysql.err.MySQLError) and len(e.args) > 1 else str(e)
        hint = ""
        if "Access denied" in msg:
            hint = "\nCheck the username and password."
        elif "Unknown database" in msg:
            hint = "\nThe default schema doesn't exist. Leave it empty or pick another."
        elif "Can't connect" in msg or "Connection refused" in msg or "timed out" in msg:
            hint = "\nIs the MySQL server running, and are the host and port right?"
        elif "SSL" in msg or "certificate" in msg.lower():
            hint = "\nCheck the SSL tab (mode and certificate files)."
        return False, f"✗ Could not connect\n{msg}{hint}"
    ms = (time.time() - t0) * 1000
    try:
        with c.cursor() as cur:
            cur.execute("SELECT VERSION(), CURRENT_USER(), DATABASE()")
            ver, who, dbname = cur.fetchone()
            cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            row = cur.fetchone()
            cipher = row[1] if row else ""
    finally:
        c.close()
    via = {"tcp": f"{p['host']}:{p['port']}", "socket": p.get("socket"),
           "ssh": f"{p['ssh_user']}@{p['ssh_host']} → {p['host']}:{p['port']}"}[p["method"]]
    return True, (f"✓ Connected in {ms:.0f} ms\n"
                  f"MySQL {ver} as {who} via {METHODS[p['method']]} ({via})\n"
                  + (f"Default schema: ⚠ '{gone}' no longer exists — opened without one   ·   " if gone else
                     f"Default schema: {dbname or '(none)'}   ·   ") +
                  f"Encryption: {('TLS, ' + cipher) if cipher else 'not encrypted'}")


def open_connection(p: dict, password: str | None = None, database: str | None = None):
    """pymysql.connect() for profile p, enforcing the SSL mode."""
    import pymysql
    c = pymysql.connect(**pymysql_kwargs(p, password, database))
    if p["method"] != "socket" and p.get("ssl_mode") in ("required", "verify_ca", "verify_identity") \
            and not isinstance(getattr(c, "_sock", None), _ssl.SSLSocket):
        c.close()
        raise ConnectionError("SSL is required by this connection, but the server did not offer it.")
    return c
