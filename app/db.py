"""Small MySQL helper layer for the SQL Practice app (uses PyMySQL).

Connects as root on 127.0.0.1. If you later give root a password, put it in
~/.my.cnf under [client] (password=...) and both this app and `mysql` will use it.
"""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from datetime import date

import pymysql
from pymysql.converters import escape_string

SYSTEM_DBS = {"information_schema", "performance_schema", "mysql", "sys"}
MY_CNF = os.path.expanduser("~/.my.cnf")


import connections as cx  # noqa: E402

ACTIVE: dict = cx.default_profile()   # the connection the app is using
_PW: dict[str, str] = {}               # passwords for this session (from Keychain or typed)


def use(profile: dict, password: str | None = None) -> None:
    """Switch the whole app to another saved connection."""
    global ACTIVE
    ACTIVE = profile
    if password is not None:
        _PW[profile["id"]] = password
    elif profile["id"] not in _PW:
        _PW[profile["id"]] = cx.get_password(profile["id"]) or ""


def password() -> str:
    return _PW.get(ACTIVE["id"], "")


@contextmanager
def conn(db: str | None = None):
    c = cx.open_connection(ACTIVE, password(), db)
    try:
        yield c
    finally:
        c.close()


def cli(program: str = "mysql") -> tuple[list[str], str]:
    """argv start for mysql/mysqldump on the active connection, plus a temp file to delete."""
    path = cx.cli_defaults_file(ACTIVE, password())
    from paths import tool
    return [tool(program), f"--defaults-extra-file={path}"], path


def q(name: str) -> str:
    """Quote an identifier: students -> `students`."""
    return "`" + str(name).replace("`", "``") + "`"


def lit(value) -> str:
    """SQL literal for showing generated SQL to the learner."""
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        return "X'" + bytes(value).hex().upper() + "'"
    return "'" + escape_string(str(value)) + "'"


def query(sql: str, args=None, db: str | None = None):
    with conn(db) as c, c.cursor() as cur:
        cur.execute(sql, args)
        cols = [d[0] for d in cur.description] if cur.description else []
        return cols, list(cur.fetchall())


def execute(sql: str, args=None, db: str | None = None) -> int:
    with conn(db) as c, c.cursor() as cur:
        return cur.execute(sql, args)


def databases() -> list[str]:
    _, rows = query("SHOW DATABASES")
    return [r[0] for r in rows if r[0] not in SYSTEM_DBS]


def tables(db: str) -> list[tuple[str, str]]:
    """[(name, 'BASE TABLE' | 'VIEW')]"""
    _, rows = query(
        "SELECT TABLE_NAME, TABLE_TYPE FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA=%s ORDER BY TABLE_NAME", (db,))
    return [(r[0], r[1]) for r in rows]


def row_count(db: str, table: str) -> int:
    _, rows = query(f"SELECT COUNT(*) FROM {q(db)}.{q(table)}")
    return int(rows[0][0])


def columns(db: str, table: str) -> list[dict]:
    cols, rows = query(
        "SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_KEY, COLUMN_DEFAULT, EXTRA "
        "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
        "ORDER BY ORDINAL_POSITION", (db, table))
    out = []
    for name, ctype, nullable, key, default, extra in rows:
        out.append(dict(name=name, type=ctype, null=nullable == "YES", key=key or "",
                        default=default, extra=extra or ""))
    return out


def primary_key(db: str, table: str) -> list[str]:
    _, rows = query(
        "SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE "
        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s AND CONSTRAINT_NAME='PRIMARY' "
        "ORDER BY ORDINAL_POSITION", (db, table))
    return [r[0] for r in rows]


def foreign_keys(db: str, table: str | None = None) -> list[dict]:
    sql = ("SELECT TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME, CONSTRAINT_NAME "
           "FROM information_schema.KEY_COLUMN_USAGE "
           "WHERE TABLE_SCHEMA=%s AND REFERENCED_TABLE_NAME IS NOT NULL")
    args: tuple = (db,)
    if table:
        sql += " AND TABLE_NAME=%s"
        args += (table,)
    _, rows = query(sql + " ORDER BY TABLE_NAME, ORDINAL_POSITION", args)
    return [dict(table=r[0], column=r[1], ref_table=r[2], ref_column=r[3], name=r[4]) for r in rows]


def indexes(db: str, table: str) -> list[dict]:
    cols, rows = query(f"SHOW INDEX FROM {q(db)}.{q(table)}")
    out: dict[str, dict] = {}
    for r in rows:
        d = dict(zip(cols, r))
        ix = out.setdefault(d["Key_name"], dict(name=d["Key_name"], unique=not d["Non_unique"], columns=[]))
        ix["columns"].append(d["Column_name"])
    return list(out.values())


def create_statement(db: str, table: str) -> str:
    _, rows = query(f"SHOW CREATE TABLE {q(db)}.{q(table)}")
    return rows[0][1] + ";"


# ---------- building SQL from the table designer ----------

NUMERIC = re.compile(r"^-?\d+(\.\d+)?$")
DEFAULT_KEYWORDS = {"NULL", "CURRENT_TIMESTAMP", "CURRENT_DATE", "NOW()", "TRUE", "FALSE"}


def column_sql(c: dict) -> str:
    """c: name, type, nn, ai, unique, default (str), pk (used by caller)."""
    parts = [q(c["name"]), c["type"].strip() or "VARCHAR(255)"]
    if c.get("nn") or c.get("pk"):
        parts.append("NOT NULL")
    if c.get("ai"):
        parts.append("AUTO_INCREMENT")
    if c.get("unique") and not c.get("pk"):
        parts.append("UNIQUE")
    d = (c.get("default") or "").strip()
    if d:
        if d.upper() in DEFAULT_KEYWORDS or NUMERIC.match(d) or (d.startswith("(") and d.endswith(")")):
            parts.append(f"DEFAULT {d}")
        else:
            parts.append(f"DEFAULT {lit(d.strip(chr(39)))}")
    return " ".join(parts)


def create_table_sql(name: str, cols: list[dict]) -> str:
    lines = ["  " + column_sql(c) for c in cols]
    pk = [q(c["name"]) for c in cols if c.get("pk")]
    if pk:
        lines.append(f"  PRIMARY KEY ({', '.join(pk)})")
    for c in cols:
        ref = (c.get("ref") or "").strip()
        if ref and "." in ref:
            rt, rc = ref.split(".", 1)
            lines.append(f"  FOREIGN KEY ({q(c['name'])}) REFERENCES {q(rt)}({q(rc)})")
    return f"CREATE TABLE {q(name)} (\n" + ",\n".join(lines) + "\n);"


# ---------- CSV import helpers ----------

def infer_type(values: list[str]) -> str:
    vals = [v for v in values if v != ""]
    if not vals:
        return "VARCHAR(255)"
    if all(re.fullmatch(r"-?\d{1,9}", v) for v in vals):
        return "INT"
    if all(re.fullmatch(r"-?\d+", v) for v in vals):
        return "BIGINT"
    if all(re.fullmatch(r"-?\d*\.\d+|-?\d+\.\d*", v) or re.fullmatch(r"-?\d+", v) for v in vals):
        return "DECIMAL(12,2)" if all(len(v.split(".")[-1]) <= 2 for v in vals if "." in v) else "DOUBLE"
    if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) for v in vals):
        return "DATE"
    if all(re.fullmatch(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?", v) for v in vals):
        return "DATETIME"
    longest = max(len(v) for v in vals)
    return "TEXT" if longest > 255 else "VARCHAR(255)"


def safe_name(s: str) -> str:
    s = re.sub(r"\W+", "_", s.strip()).strip("_").lower()
    return s or "col"


def today() -> str:
    return date.today().isoformat()


# ---------- users & passwords ----------

ACCESS_LEVELS = {
    "full": ("Full access (everything)", "ALL PRIVILEGES"),
    "write": ("Read & write data", "SELECT, INSERT, UPDATE, DELETE"),
    "read": ("Read only", "SELECT"),
}


def users() -> list[dict]:
    _, rows = query(
        "SELECT User, Host, authentication_string <> '' AS has_pw, account_locked, plugin, "
        "(account_locked='Y' AND password_expired='Y' AND authentication_string='') AS is_role "
        "FROM mysql.user ORDER BY is_role, User <> 'root', User, Host")
    return [dict(user=r[0], host=r[1], has_pw=bool(r[2]), locked=r[3] == "Y", plugin=r[4],
                 system=r[0].startswith("mysql."), role=bool(r[5])) for r in rows]


def grants(user: str, host: str) -> list[str]:
    _, rows = query("SHOW GRANTS FOR %s@%s", (user, host))
    return [r[0] for r in rows]


def access_summary(user: str, host: str) -> str:
    """Short text like 'all databases' or 'practice (read & write), shop (read only)'."""
    rank = {"read only": 1, "read & write": 2, "full": 3}
    best: dict[str, str] = {}
    for g in grants(user, host):
        m = re.match(r"GRANT (.+?) ON (.+?) TO ", g)
        if not m:
            continue
        privs, target = m.group(1), m.group(2).replace("`", "")
        if privs == "USAGE" or privs.startswith("PROXY") or "." not in target:
            continue
        full = privs.startswith("ALL") or privs.count(",") > 10
        level = "full" if full else "read only" if privs == "SELECT" else "read & write"
        name = "all databases" if target == "*.*" else target.removesuffix(".*")
        if rank[level] > rank.get(best.get(name, ""), 0):
            best[name] = level
    return ", ".join(f"{n} ({lv})" for n, lv in best.items()) or "no databases"


def password_problem(pw: str) -> str | None:
    if '"' in pw or "\\" in pw:
        return 'Please don\'t use " or \\ in the password (they break the saved login file).'
    return None


def remember_root_password(password: str) -> None:
    """Store root's password in ~/.my.cnf ([client]) so mysql, mysqldump and this app log in.
    An empty password removes it from the file."""
    import configparser
    cp = configparser.ConfigParser(allow_no_value=True, strict=False, interpolation=None)
    cp.optionxform = str  # keep key case
    if os.path.exists(MY_CNF):
        cp.read(MY_CNF)
    if not cp.has_section("client"):
        cp.add_section("client")
    cp.set("client", "user", "root")
    if password:
        cp.set("client", "password", '"' + password + '"')  # caller rejects " and \\
    elif cp.has_option("client", "password"):
        cp.remove_option("client", "password")
    fd = os.open(MY_CNF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("# Written by SQL Practice (sql). mysql, mysqldump and the sql app read this.\n")
        cp.write(f)
    os.chmod(MY_CNF, 0o600)


# ---------------- views, routines, triggers, events ----------------

def schema_objects() -> dict[tuple[str, str], list[tuple[str, str]]]:
    """{(db, KIND): [(name, short info)]}"""
    out: dict[tuple[str, str], list[tuple[str, str]]] = {}
    sysdb = "('information_schema','performance_schema','mysql','sys')"
    _, rows = query(f"SELECT TABLE_SCHEMA, TABLE_NAME, '' FROM information_schema.VIEWS "
                    f"WHERE TABLE_SCHEMA NOT IN {sysdb} ORDER BY TABLE_NAME")
    for d, n, i in rows:
        out.setdefault((d, "VIEW"), []).append((n, i))
    _, rows = query(f"SELECT ROUTINE_SCHEMA, ROUTINE_TYPE, ROUTINE_NAME, COALESCE(DTD_IDENTIFIER,'') "
                    f"FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA NOT IN {sysdb} ORDER BY ROUTINE_NAME")
    for d, k, n, ret in rows:
        out.setdefault((d, k), []).append((n, f"→ {ret}" if ret else ""))
    _, rows = query(f"SELECT TRIGGER_SCHEMA, TRIGGER_NAME, CONCAT(ACTION_TIMING,' ',EVENT_MANIPULATION,' ON ',"
                    f"EVENT_OBJECT_TABLE) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA NOT IN {sysdb} "
                    f"ORDER BY TRIGGER_NAME")
    for d, n, i in rows:
        out.setdefault((d, "TRIGGER"), []).append((n, i))
    _, rows = query(f"SELECT EVENT_SCHEMA, EVENT_NAME, STATUS FROM information_schema.EVENTS "
                    f"WHERE EVENT_SCHEMA NOT IN {sysdb} ORDER BY EVENT_NAME")
    for d, n, st in rows:
        out.setdefault((d, "EVENT"), []).append((n, st.lower()))
    return out


def object_definition(dbname: str, kind: str, name: str) -> str:
    with conn(dbname) as c, c.cursor() as cur:
        cur.execute(f"SHOW CREATE {kind} {q(dbname)}.{q(name)}")
        cols = [d[0] for d in cur.description]
        row = cur.fetchone()
    for i, col in enumerate(cols):
        if col.startswith("Create ") or col == "SQL Original Statement":
            text = row[i]
            break
    else:
        text = row[1]
    text = re.sub(r"\s+DEFINER=`[^`]*`@`[^`]*`", "", text, count=1)       # keep it readable
    text = re.sub(r"\s+SQL SECURITY DEFINER", "", text, count=1)
    text = re.sub(r"ALGORITHM=UNDEFINED\s+", "", text, count=1)
    if kind == "VIEW":
        import sqlparse
        m = re.match(r"(CREATE\s+VIEW\s+\S+\s+AS\s+)(.*)", text, re.S | re.I)
        if m:
            text = m.group(1).rstrip() + "\n" + sqlparse.format(m.group(2), reindent=True, keyword_case="upper")
    return text.strip() + (";" if kind == "VIEW" else "")


_NAME_RE = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:ALGORITHM|SQL\s+SECURITY|DEFINER)\s*=?\s*\S+\s+)*"
                      r"(?:VIEW|PROCEDURE|FUNCTION|TRIGGER|EVENT)\s+(?:IF\s+NOT\s+EXISTS\s+)?"
                      r"(?:`?[\w$]+`?\.)?`?([\w$]+)`?", re.I)


def apply_object(dbname: str, kind: str, old_name: str | None, old_sql: str | None, new_sql: str) -> str:
    """Replace (or create) an object; if the new version fails, the old one is restored."""
    m = _NAME_RE.match(new_sql.strip())
    if not m:
        raise ValueError(f"Start with CREATE {kind} name ...")
    new_name = m.group(1)
    if kind == "VIEW":
        sql = re.sub(r"^\s*CREATE\s+(?!OR\s+REPLACE)", "CREATE OR REPLACE ", new_sql, count=1, flags=re.I)
        with conn(dbname) as c, c.cursor() as cur:
            cur.execute(sql.rstrip(";"))
            if old_name and old_name != new_name:
                cur.execute(f"DROP VIEW IF EXISTS {q(old_name)}")
        return new_name
    with conn(dbname) as c, c.cursor() as cur:
        if old_name:
            cur.execute(f"DROP {kind} IF EXISTS {q(old_name)}")
        try:
            cur.execute(new_sql.rstrip().rstrip(";") if kind == "VIEW" else new_sql.strip())
        except Exception:
            if old_sql:
                cur.execute(old_sql)
            raise
    return new_name


def routine_params(dbname: str, name: str) -> list[str]:
    _, rows = query("SELECT PARAMETER_NAME FROM information_schema.PARAMETERS WHERE SPECIFIC_SCHEMA=%s "
                    "AND SPECIFIC_NAME=%s AND PARAMETER_NAME IS NOT NULL ORDER BY ORDINAL_POSITION", (dbname, name))
    return [r[0] for r in rows]


def model_sql(dbname: str) -> str:
    """The whole database structure as one script (Workbench's 'forward engineer')."""
    out = [f"-- Structure of `{dbname}` (no data), made by SQL Practice on {today()}",
           f"CREATE DATABASE IF NOT EXISTS {q(dbname)};", f"USE {q(dbname)};", "SET FOREIGN_KEY_CHECKS = 0;", ""]
    for t, ty in tables(dbname):
        if ty == "VIEW":
            continue
        out.append(create_statement(dbname, t))
        out.append("")
    objs = schema_objects()
    for name, _ in objs.get((dbname, "VIEW"), []):
        out.append(object_definition(dbname, "VIEW", name).replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1))
        out.append("")
    blocks = []
    for kind in ("PROCEDURE", "FUNCTION", "TRIGGER", "EVENT"):
        for name, _ in objs.get((dbname, kind), []):
            blocks.append(f"DROP {kind} IF EXISTS {q(name)} //\n{object_definition(dbname, kind, name)} //")
    if blocks:
        out += ["DELIMITER //", *blocks, "DELIMITER ;", ""]
    out.append("SET FOREIGN_KEY_CHECKS = 1;")
    return "\n".join(out) + "\n"
