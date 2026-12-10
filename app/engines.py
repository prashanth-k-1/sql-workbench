"""Other database engines: PostgreSQL, Microsoft SQL Server and SQLite, next to MySQL.

A connection profile has  engine = mysql | postgres | mssql | sqlite  (missing = mysql).
For the non-MySQL engines this module gives
  • open(p, pw, db)        a connection that looks like the pymysql one the app already uses
                           (cursor(), ping, select_db, autocommit, commit/rollback, server_status, cancel…),
  • test / databases / catalog / primary_key   for Home, the sidebar, autocomplete and grid editing,
  • quote / select_rows    the small SQL differences between engines.
MySQL keeps using pymysql directly, with all the MySQL-only tools (server pages, EXPLAIN, ER, …)."""

from __future__ import annotations

import os
import re
import sqlite3
import time
from pathlib import Path

ENGINES = {"mysql": "MySQL", "postgres": "PostgreSQL", "mssql": "SQL Server", "sqlite": "SQLite"}
ICONS = {"mysql": "🐬", "postgres": "🐘", "mssql": "▣", "sqlite": "🪶"}
PORTS = {"mysql": 3306, "postgres": 5432, "mssql": 1433, "sqlite": 0}
SYSTEM_SCHEMAS = {
    "postgres": ("pg_catalog", "information_schema", "pg_toast"),
    "mssql": ("sys", "INFORMATION_SCHEMA", "guest", "db_owner", "db_accessadmin", "db_securityadmin",
              "db_ddladmin", "db_backupoperator", "db_datareader", "db_datawriter", "db_denydatareader",
              "db_denydatawriter"),
    "sqlite": (),
}


def engine(p: dict) -> str:
    return p.get("engine") or "mysql"


def is_mysql(p: dict) -> bool:
    return engine(p) == "mysql"


def label(p: dict) -> str:
    return ENGINES.get(engine(p), "MySQL")


def quote(eng: str, name: str) -> str:
    if eng == "mysql":
        return "`" + name.replace("`", "``") + "`"
    if eng == "mssql":
        return "[" + name.replace("]", "]]") + "]"
    return '"' + name.replace('"', '""') + '"'


def qualified(eng: str, schema: str | None, table: str) -> str:
    if eng == "sqlite" or not schema or (eng == "postgres" and schema == "public") or (
            eng == "mssql" and schema == "dbo"):
        return quote(eng, table)
    return quote(eng, schema) + "." + quote(eng, table)


def select_rows(eng: str, schema: str | None, table: str, n: int = 1000) -> str:
    t = qualified(eng, schema, table)
    return f"SELECT TOP {n} * FROM {t};" if eng == "mssql" else f"SELECT * FROM {t} LIMIT {n};"


def placeholders(eng: str, sql: str) -> str:
    """The app writes %s placeholders (pymysql / psycopg / pymssql style); SQLite wants ?."""
    return sql.replace("%s", "?") if eng == "sqlite" else sql


def sqlite_path(p: dict) -> str:
    return os.path.expanduser(p.get("file") or p.get("schema") or "")


# =====================================================================
#  raw connections
# =====================================================================

def _host_port(p: dict) -> tuple[str, int]:
    if p.get("method") == "ssh":
        import connections as cx
        return "127.0.0.1", cx.tunnel_port(p)
    if p.get("method") == "socket" and engine(p) == "postgres":     # socket field: its folder or the file
        sock = p.get("socket") or "/tmp"
        return (os.path.dirname(sock) if ".s.PGSQL" in sock else sock), int(p.get("port") or 5432)
    return p.get("host") or "127.0.0.1", int(p.get("port") or PORTS[engine(p)])


def raw_connect(p: dict, password: str | None, database: str | None):
    eng = engine(p)
    timeout = int(p.get("connect_timeout") or 10)
    if eng == "postgres":
        import psycopg
        host, port = _host_port(p)
        ssl = {"disabled": "disable", "preferred": "prefer", "required": "require", "verify_ca": "verify-ca",
               "verify_identity": "verify-full"}.get(p.get("ssl_mode", "preferred"), "prefer")
        kw = dict(host=host, port=port, user=p.get("user") or None, password=password or None,
                  dbname=database or p.get("schema") or "postgres", connect_timeout=timeout, autocommit=True)
        if not host.startswith("/"):
            kw["sslmode"] = ssl
            if p.get("ssl_ca"):
                kw["sslrootcert"] = os.path.expanduser(p["ssl_ca"])
        return psycopg.connect(**kw)
    if eng == "mssql":
        import pymssql
        host, port = _host_port(p)
        c = pymssql.connect(server=host, port=str(port), user=p.get("user") or None, password=password or None,
                            database=database or p.get("schema") or "", login_timeout=timeout, charset="UTF-8",
                            autocommit=True)
        return c
    if eng == "sqlite":
        path = sqlite_path(p)
        if not path:
            raise ConnectionError("Choose the SQLite database file for this connection.")
        if not os.path.exists(path) and not p.get("create_file"):
            raise ConnectionError(f"There is no SQLite file at {path}")
        c = sqlite3.connect(path, check_same_thread=False, timeout=timeout, isolation_level=None)
        c.execute("PRAGMA foreign_keys = ON")
        return c
    raise ValueError(f"unknown engine {eng}")


# =====================================================================
#  the adapter the app's session code talks to
# =====================================================================

class _Cursor:
    def __init__(self, conn: "Conn") -> None:
        self.conn = conn
        self.cur = conn.raw.cursor()
        self._result = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def execute(self, sql: str, args=None) -> int:
        sql = placeholders(self.conn.eng, sql)
        c = self.conn
        if c.eng == "sqlite" and not c._auto and not c.raw.in_transaction and not re.match(
                r"\s*(SELECT|PRAGMA|EXPLAIN|BEGIN|COMMIT|ROLLBACK|END|SAVEPOINT|RELEASE)\b", sql, re.I):
            c.raw.execute("BEGIN")          # manual-commit mode: a change opens a transaction, like MySQL
        if args is None:
            self.cur.execute(sql)
        else:
            self.cur.execute(sql, args)
        rc = self.cur.rowcount
        return rc if rc is not None and rc >= 0 else 0

    def executemany(self, sql: str, seq) -> int:
        self.cur.executemany(placeholders(self.conn.eng, sql), seq)
        return max(self.cur.rowcount or 0, 0)

    @property
    def description(self):
        return self.cur.description

    @property
    def rowcount(self):
        return self.cur.rowcount

    def fetchall(self):
        return [tuple(r) for r in self.cur.fetchall()]

    def fetchone(self):
        r = self.cur.fetchone()
        return tuple(r) if r is not None else None

    def fetchmany(self, n: int):
        return [tuple(r) for r in self.cur.fetchmany(n)]

    def nextset(self):
        fn = getattr(self.cur, "nextset", None)
        if fn is None:
            return None
        try:
            return fn()
        except Exception:
            return None

    def close(self) -> None:
        try:
            self.cur.close()
        except Exception:
            pass


class Conn:
    """Looks enough like a pymysql connection for the editor's session, transactions and Stop."""

    def __init__(self, p: dict, password: str | None, database: str | None) -> None:
        self.p, self.pw, self.eng = p, password, engine(p)
        self.database = database
        self.raw = raw_connect(p, password, database)
        self._auto = True
        self.open = True
        self._result = None

    # pymysql-style API
    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def ping(self, reconnect: bool = False) -> None:
        if not self.open:
            raise ConnectionError("closed")
        if self.eng == "postgres" and self.raw.closed:
            raise ConnectionError("closed")
        if self.eng == "mssql":
            cur = self.raw.cursor()
            try:
                cur.execute("SELECT 1")
                cur.fetchall()
            finally:
                cur.close()

    def select_db(self, name: str) -> None:
        if self.eng == "mssql":
            cur = self.raw.cursor()
            cur.execute(f"USE {quote('mssql', name)}")
            cur.close()
        elif self.eng == "postgres":           # a PostgreSQL connection belongs to one database: reconnect
            try:
                self.raw.close()
            except Exception:
                pass
            self.raw = raw_connect(self.p, self.pw, name)
            self.raw.autocommit = self._auto
        self.database = name

    def autocommit(self, on: bool) -> None:
        on = bool(on)
        if self.eng == "postgres":
            if on and self.in_tx():
                self.raw.commit()
            self.raw.autocommit = on
        elif self.eng == "mssql":
            if on and self.in_tx():
                self.raw.commit()
            self.raw.autocommit(on)
        else:   # sqlite: the cursor opens a transaction before the first change while auto-commit is off
            if on and self.raw.in_transaction:
                self.raw.execute("COMMIT")
        self._auto = on

    def get_autocommit(self) -> bool:
        return self._auto

    def in_tx(self) -> bool:
        try:
            if self.eng == "postgres":
                from psycopg.pq import TransactionStatus
                return self.raw.info.transaction_status in (TransactionStatus.INTRANS, TransactionStatus.INERROR)
            if self.eng == "sqlite":
                return bool(self.raw.in_transaction)
            cur = self.raw.cursor()
            cur.execute("SELECT @@TRANCOUNT")
            n = cur.fetchone()[0]
            cur.close()
            return bool(n)
        except Exception:
            return False

    @property
    def server_status(self) -> int:
        return 1 if self.in_tx() else 0

    def begin(self) -> None:
        if self.eng == "sqlite":
            if not self.raw.in_transaction:
                self.raw.execute("BEGIN")
        elif self.eng == "postgres":
            self.raw.autocommit = False
        else:
            self.raw.autocommit(False)

    def commit(self) -> None:
        if self.eng == "sqlite":
            if self.raw.in_transaction:
                self.raw.execute("COMMIT")
        else:
            self.raw.commit()
            if self.eng == "postgres":
                self.raw.autocommit = self._auto
            elif self.eng == "mssql":
                self.raw.autocommit(self._auto)

    def rollback(self) -> None:
        if self.eng == "sqlite":
            if self.raw.in_transaction:
                self.raw.execute("ROLLBACK")
        else:
            self.raw.rollback()
            if self.eng == "postgres":
                self.raw.autocommit = self._auto
            elif self.eng == "mssql":
                self.raw.autocommit(self._auto)

    def thread_id(self) -> int:
        return id(self)

    def cancel(self) -> None:
        """Stop the running statement (from another thread)."""
        if self.eng == "postgres":
            self.raw.cancel_safe() if hasattr(self.raw, "cancel_safe") else self.raw.cancel()
        elif self.eng == "sqlite":
            self.raw.interrupt()
        else:
            self.raw.cancel() if hasattr(self.raw, "cancel") else None

    def close(self) -> None:
        self.open = False
        try:
            self.raw.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def open_conn(p: dict, password: str | None = None, database: str | None = None) -> Conn:
    return Conn(p, password, database)


def error_text(e: Exception) -> str:
    """One readable line for a driver error."""
    a = getattr(e, "args", ())
    if len(a) >= 2 and isinstance(a[0], int) and isinstance(a[1], (str, bytes)):     # pymssql / pymysql
        msg = a[1].decode(errors="replace") if isinstance(a[1], bytes) else a[1]
        msg = msg.split("DB-Lib error")[0].strip().rstrip(".") if "DB-Lib" in msg else msg
        return f"ERROR {a[0]}: {msg}"
    diag = getattr(e, "diag", None)                # psycopg
    if diag is not None and getattr(diag, "message_primary", None):
        s = f"ERROR {getattr(e, 'sqlstate', '') or ''}: {diag.message_primary}".replace("ERROR : ", "ERROR: ")
        if diag.message_hint:
            s += f"  (hint: {diag.message_hint})"
        return s
    return f"ERROR: {str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__}"


# =====================================================================
#  catalog: what the sidebar, autocomplete and grid editing need
# =====================================================================

def _q(c: Conn, sql: str, args=()):
    with c.cursor() as cur:
        cur.execute(sql, args or None)
        return cur.fetchall()


def test(p: dict, password: str | None = None) -> tuple[bool, str]:
    t0 = time.time()
    try:
        c = open_conn(p, password, None)
    except Exception as e:
        msg = error_text(e).replace("ERROR: ", "")
        hint = ""
        low = msg.lower()
        if "password" in low or "login failed" in low or "authentication" in low:
            hint = "\nCheck the username and password."
        elif "refused" in low or "timeout" in low or "could not connect" in low or "unable to connect" in low:
            hint = f"\nIs the {label(p)} server running, and are the host and port right?"
        return False, f"✗ Could not connect\n{msg}{hint}"
    ms = (time.time() - t0) * 1000
    try:
        eng = c.eng
        if eng == "postgres":
            ver, who, dbname = _q(c, "SELECT version(), current_user, current_database()")[0]
            ver = ver.split(" on ")[0]
        elif eng == "mssql":
            ver, who, dbname = _q(c, "SELECT @@VERSION, SUSER_NAME(), DB_NAME()")[0]
            ver = ver.splitlines()[0]
        else:
            ver, who, dbname = "SQLite " + sqlite3.sqlite_version, "", sqlite_path(p)
    finally:
        c.close()
    who = f" as {who}" if who else " (a file — no login needed)"
    return True, f"✓ Connected in {ms:.0f} ms\n{ver}{who}\nDatabase: {dbname}"


def databases(c: Conn) -> list[str]:
    if c.eng == "postgres":
        return [r[0] for r in _q(c, "SELECT datname FROM pg_database WHERE NOT datistemplate AND datallowconn "
                                    "ORDER BY datname")]
    if c.eng == "mssql":
        return [r[0] for r in _q(c, "SELECT name FROM sys.databases WHERE HAS_DBACCESS(name) = 1 ORDER BY name")]
    return [Path(c.database or sqlite_path(c.p)).name]


def current_database(c: Conn) -> str:
    if c.eng == "postgres":
        return _q(c, "SELECT current_database()")[0][0]
    if c.eng == "mssql":
        return _q(c, "SELECT DB_NAME()")[0][0]
    return Path(sqlite_path(c.p)).name


def catalog(c: Conn) -> dict[str, dict[str, dict]]:
    """{schema: {table: {"kind": "table"|"view", "columns": [(name, type, is_pk)]}}} for the current database."""
    out: dict[str, dict[str, dict]] = {}
    if c.eng == "sqlite":
        tabs = _q(c, "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') "
                     "AND name NOT LIKE 'sqlite_%' ORDER BY name")
        main = out.setdefault("main", {})
        for name, kind in tabs:
            cols = _q(c, f"PRAGMA table_info({quote('sqlite', name)})")
            main[name] = {"kind": kind, "columns": [(r[1], r[2] or "", bool(r[5])) for r in cols]}
        return out
    sysd = SYSTEM_SCHEMAS[c.eng]
    marks = ",".join(["%s"] * len(sysd))
    rows = _q(c, "SELECT t.table_schema, t.table_name, t.table_type FROM information_schema.tables t "
                 f"WHERE t.table_schema NOT IN ({marks}) ORDER BY t.table_schema, t.table_name", sysd)
    for s, t, ty in rows:
        out.setdefault(s, {})[t] = {"kind": "view" if "VIEW" in ty.upper() else "table", "columns": []}
    pks = set()
    for s, t, col in _q(
            c, "SELECT k.table_schema, k.table_name, k.column_name FROM information_schema.table_constraints tc "
               "JOIN information_schema.key_column_usage k ON k.constraint_name = tc.constraint_name "
               "AND k.table_schema = tc.table_schema AND k.table_name = tc.table_name "
               f"WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema NOT IN ({marks})", sysd):
        pks.add((s, t, col))
    for s, t, col, ty, n in _q(
            c, "SELECT table_schema, table_name, column_name, data_type, character_maximum_length "
               f"FROM information_schema.columns WHERE table_schema NOT IN ({marks}) "
               "ORDER BY table_schema, table_name, ordinal_position", sysd):
        if s in out and t in out[s]:
            tyt = f"{ty}({n})" if n and n > 0 else (f"{ty}(max)" if n == -1 else ty)
            out[s][t]["columns"].append((col, tyt, (s, t, col) in pks))
    return out


def primary_key(c: Conn, schema: str | None, table: str) -> list[str]:
    if c.eng == "sqlite":
        cols = _q(c, f"PRAGMA table_info({quote('sqlite', table)})")
        return [r[1] for r in sorted(cols, key=lambda r: r[5]) if r[5]]
    return [r[0] for r in _q(
        c, "SELECT k.column_name FROM information_schema.table_constraints tc "
           "JOIN information_schema.key_column_usage k ON k.constraint_name = tc.constraint_name "
           "AND k.table_schema = tc.table_schema AND k.table_name = tc.table_name "
           "WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = %s AND tc.table_name = %s "
           "ORDER BY k.ordinal_position", (schema or default_schema(c.eng), table))]


def default_schema(eng: str) -> str:
    return {"postgres": "public", "mssql": "dbo", "sqlite": "main"}.get(eng, "")


# =====================================================================
#  grid editing for simple one-table SELECTs
# =====================================================================


_SIMPLE = re.compile(
    r"^\s*SELECT\s+(?:TOP\s+\d+\s+)?(?P<cols>.+?)\s+FROM\s+(?P<tab>(?:[\"\[`]?[\w$]+[\"\]`]?\.)?[\"\[`]?[\w$]+[\"\]`]?)"
    r"(?P<rest>\s+(?:WHERE|ORDER|LIMIT|OFFSET|FETCH)\b.*)?\s*;?\s*$", re.I | re.S)


def _unq(s: str) -> str:
    return s.strip().strip('"[]`')


def edit_target(c: Conn, stmt: str, headers: list[str]) -> tuple[dict | None, str]:
    """Can a result from a non-MySQL engine be edited in the grid? Only for SELECT … FROM one_table with the
    whole primary key among the result's columns."""
    m = _SIMPLE.match(stmt.split("--")[0] if stmt.lstrip().startswith("--") else stmt)
    if not m or re.search(r"\b(JOIN|GROUP\s+BY|UNION|DISTINCT|HAVING)\b|\(", m.group("cols") + (m.group("rest") or ""),
                          re.I):
        return None, "read-only: only a plain SELECT from one table can be edited"
    parts = m.group("tab").split(".")
    schema, table = (_unq(parts[0]), _unq(parts[1])) if len(parts) == 2 else (default_schema(c.eng), _unq(parts[0]))
    cols_text = m.group("cols").strip()
    try:
        pk = primary_key(c, schema, table)
        if c.eng == "postgres" and pk == [] and len(parts) == 1:
            sp = _q(c, "SELECT table_schema FROM information_schema.tables WHERE table_name=%s "
                       "AND table_schema = ANY(current_schemas(false)) LIMIT 1", (table,))
            if sp:
                schema = sp[0][0]
                pk = primary_key(c, schema, table)
    except Exception:
        pk = []
    if not pk:
        return None, f"read-only: {table} has no primary key (or is a view)"
    if cols_text != "*" and any(" " in x.strip() and not x.strip().startswith(('"', "[")) for x in cols_text.split(",")):
        return None, "read-only: column aliases can't be edited"
    cols = [h if h else None for h in headers]
    missing = [k for k in pk if k not in cols]
    if missing:
        return None, f"read-only: add {', '.join(missing)} to the SELECT to edit {table}"
    return dict(db=c.database, table=table, schema=schema, engine=c.eng, cols=cols,
                pk={k: cols.index(k) for k in pk}), ""
