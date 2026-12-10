"""Migration sources for other database servers: PostgreSQL and Microsoft SQL Server.

Each source has the same three methods the migration wizard uses for SQLite:
    tables() -> [(name, rows)]      plan(table) -> {columns, defs, indexes, fks, types}      rows(table) -> chunks
Types are mapped to the closest MySQL type; values MySQL can't take directly (UUIDs, arrays, JSON objects,
time zones, intervals, IP addresses…) are converted on the way."""

from __future__ import annotations

import datetime as dt
import decimal
import ipaddress
import json
import re
import uuid

from db import q

BATCH = 500
RULES = {"a": "NO ACTION", "r": "RESTRICT", "c": "CASCADE", "n": "SET NULL", "d": "RESTRICT",
         "NO_ACTION": "NO ACTION", "CASCADE": "CASCADE", "SET_NULL": "SET NULL", "SET_DEFAULT": "RESTRICT"}


def convert(v):
    """A source value as something pymysql can insert."""
    if v is None or isinstance(v, (int, float, str, bytes, decimal.Decimal)):
        return v
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (memoryview, bytearray)):
        return bytes(v)
    if isinstance(v, dt.datetime):
        if v.tzinfo is not None:
            v = v.astimezone(dt.timezone.utc).replace(tzinfo=None)     # stored as UTC
        return v
    if isinstance(v, dt.time) and v.tzinfo is not None:
        return v.replace(tzinfo=None)
    if isinstance(v, (dt.date, dt.time)):
        return v
    if isinstance(v, dt.timedelta):
        return str(v)
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, default=str)
    if isinstance(v, (uuid.UUID, ipaddress._BaseAddress, ipaddress._BaseNetwork)):
        return str(v)
    return str(v)


def _len_type(base: str, n, big: str = "LONGTEXT", limit: int = 16383) -> str:
    if n is None or n < 0 or n > limit:
        return big
    return f"{base}({n})"


def _literal_default(d: str | None, mysql_type: str) -> str:
    """A source column default as a MySQL DEFAULT clause ('' when it can't be carried over)."""
    if d is None:
        return ""
    d = d.strip()
    while d.startswith("(") and d.endswith(")"):           # SQL Server wraps defaults: ((0)), ('x')
        d = d[1:-1].strip()
    d = re.sub(r"::[\w\s\[\]\"]+(\(\d+(,\d+)?\))?$", "", d)  # PostgreSQL casts: 'x'::character varying
    if "TEXT" in mysql_type or "BLOB" in mysql_type or mysql_type == "JSON":
        return ""
    up = d.upper()
    if up in ("NOW()", "CURRENT_TIMESTAMP", "GETDATE()", "SYSDATETIME()", "GETUTCDATE()", "LOCALTIMESTAMP"):
        if not mysql_type.startswith(("DATETIME", "TIMESTAMP")):
            return ""
        fsp = re.search(r"\((\d)\)", mysql_type)
        return f" DEFAULT CURRENT_TIMESTAMP({fsp.group(1)})" if fsp and fsp.group(1) != "0" else " DEFAULT CURRENT_TIMESTAMP"
    if up in ("TRUE", "FALSE"):
        return f" DEFAULT {1 if up == 'TRUE' else 0}"
    if re.fullmatch(r"-?\d+(\.\d+)?", d):
        return f" DEFAULT {d}"
    m = re.fullmatch(r"N?'((?:[^']|'')*)'", d, re.S)
    if m:
        return " DEFAULT '" + m.group(1).replace("\\", "\\\\") + "'"
    return ""


def _column_def(name: str, ty: str, nullable: bool, pk: bool, auto: bool, default: str | None) -> str:
    s = f"{q(name)} {ty}"
    if not nullable or pk:
        s += " NOT NULL"
    if auto:
        s += " AUTO_INCREMENT"
    else:
        s += _literal_default(default, ty)
    return s


def _index_type_fix(ty: str, pk_or_indexed: bool) -> str:
    """MySQL can't make a primary key / plain index on LONGTEXT — use a long VARCHAR instead."""
    if pk_or_indexed and ty == "LONGTEXT":
        return "VARCHAR(255)"
    return ty


# =====================================================================
#  PostgreSQL
# =====================================================================

def pg_type(c: dict) -> str:
    t, udt = c["data_type"], c["udt_name"]
    if t == "ARRAY":
        return "JSON"
    if t in ("smallint", "integer", "bigint"):
        return {"smallint": "SMALLINT", "integer": "INT", "bigint": "BIGINT"}[t]
    if t == "numeric":
        p, s = c["numeric_precision"], c["numeric_scale"]
        return f"DECIMAL({min(p, 65)},{min(s or 0, 30)})" if p else "DECIMAL(38,10)"
    if t == "real":
        return "FLOAT"
    if t == "double precision":
        return "DOUBLE"
    if t == "money":
        return "DECIMAL(19,2)"
    if t == "boolean":
        return "TINYINT(1)"
    if t == "character varying":
        return _len_type("VARCHAR", c["character_maximum_length"])
    if t == "character":
        n = c["character_maximum_length"] or 1
        return f"CHAR({n})" if n <= 255 else _len_type("VARCHAR", n)
    if t in ("text", "xml", "tsvector", "interval") or udt in ("citext",):
        return "LONGTEXT" if t != "interval" else "VARCHAR(64)"
    if t == "bytea":
        return "LONGBLOB"
    if t == "date":
        return "DATE"
    if t.startswith("timestamp"):
        return f"DATETIME({min(c['datetime_precision'] if c['datetime_precision'] is not None else 6, 6)})"
    if t.startswith("time"):
        return f"TIME({min(c['datetime_precision'] if c['datetime_precision'] is not None else 6, 6)})"
    if t in ("json", "jsonb"):
        return "JSON"
    if t == "uuid":
        return "CHAR(36)"
    if t in ("inet", "cidr", "macaddr", "macaddr8"):
        return "VARCHAR(50)"
    if t == "USER-DEFINED":          # enums and other custom types: kept as text
        return "VARCHAR(255)"
    return "LONGTEXT"


class PostgresSource:
    kind = "PostgreSQL"

    def __init__(self, host: str, port: int, user: str, password: str, database: str, schema: str = "public",
                 sslmode: str = "prefer") -> None:
        import psycopg
        self.schema = schema or "public"
        self.con = psycopg.connect(host=host, port=port or 5432, user=user, password=password or None,
                                   dbname=database, sslmode=sslmode, connect_timeout=8, autocommit=True)
        self.label = f"{user}@{host}:{port or 5432}/{database} (schema {self.schema})"

    def _all(self, sql: str, args=()):
        with self.con.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall()

    def tables(self) -> list[tuple[str, int]]:
        names = [r[0] for r in self._all(
            "SELECT table_name FROM information_schema.tables WHERE table_schema=%s AND table_type='BASE TABLE' "
            "ORDER BY table_name", (self.schema,))]
        out = []
        for n in names:
            out.append((n, self._all(f'SELECT COUNT(*) FROM "{self.schema}"."{n}"')[0][0]))
        return out

    def plan(self, table: str) -> dict:
        keys = ("column_name", "data_type", "udt_name", "character_maximum_length", "numeric_precision",
                "numeric_scale", "is_nullable", "column_default", "is_identity", "datetime_precision")
        cols = [dict(zip(keys, r)) for r in self._all(
            f"SELECT {', '.join(keys)} FROM information_schema.columns WHERE table_schema=%s AND table_name=%s "
            "ORDER BY ordinal_position", (self.schema, table))]
        pk = [r[0] for r in self._all(
            "SELECT a.attname FROM pg_index ix JOIN pg_class t ON t.oid=ix.indrelid "
            "JOIN pg_namespace ns ON ns.oid=t.relnamespace "
            "CROSS JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY k(attnum, n) "
            "JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.attnum "
            "WHERE ix.indisprimary AND ns.nspname=%s AND t.relname=%s ORDER BY k.n", (self.schema, table))]
        idx = [(name, uniq, list(icols)) for name, uniq, icols in self._all(
            "SELECT i.relname, ix.indisunique, array_agg(a.attname ORDER BY k.n) FROM pg_index ix "
            "JOIN pg_class t ON t.oid=ix.indrelid JOIN pg_class i ON i.oid=ix.indexrelid "
            "JOIN pg_namespace ns ON ns.oid=t.relnamespace "
            "CROSS JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY k(attnum, n) "
            "JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=k.attnum "
            "WHERE NOT ix.indisprimary AND ns.nspname=%s AND t.relname=%s "
            "GROUP BY i.relname, ix.indisunique ORDER BY i.relname", (self.schema, table))]
        fk_rows = self._all(
            "SELECT con.conname, a.attname, cf.relname, af.attname, con.confupdtype, con.confdeltype "
            "FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid "
            "JOIN pg_namespace ns ON ns.oid=c.relnamespace JOIN pg_class cf ON cf.oid=con.confrelid "
            "CROSS JOIN LATERAL unnest(con.conkey, con.confkey) WITH ORDINALITY AS k(col, refcol, n) "
            "JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.col "
            "JOIN pg_attribute af ON af.attrelid=cf.oid AND af.attnum=k.refcol "
            "WHERE con.contype='f' AND ns.nspname=%s AND c.relname=%s ORDER BY con.conname, k.n",
            (self.schema, table))
        ids: dict[str, int] = {}
        fks = [dict(id=ids.setdefault(name, len(ids) + 1), ref=ref, col=col, refcol=refcol,
                    upd=RULES.get(upd, "RESTRICT"), dele=RULES.get(dele, "RESTRICT"))
               for name, col, ref, refcol, upd, dele in fk_rows]
        indexed = set(pk) | {c for _, _, ic in idx for c in ic}
        defs, types = [], {}
        for c in cols:
            name = c["column_name"]
            ty = _index_type_fix(pg_type(c), name in indexed)
            types[name] = ty
            auto = len(pk) == 1 and name in pk and ty in ("SMALLINT", "INT", "BIGINT") and (
                c["is_identity"] == "YES" or str(c["column_default"] or "").startswith("nextval("))
            defs.append(_column_def(name, ty, c["is_nullable"] == "YES", name in pk, auto,
                                    None if str(c["column_default"] or "").startswith("nextval(") else
                                    c["column_default"]))
        if pk:
            defs.append(f"PRIMARY KEY ({', '.join(q(x) for x in pk)})")
        return dict(columns=[c["column_name"] for c in cols], defs=defs, indexes=idx, fks=fks, types=types)

    def rows(self, table: str):
        cols = [r[0] for r in self._all(
            "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s "
            "ORDER BY ordinal_position", (self.schema, table))]
        sel = ", ".join(f'"{c}"' for c in cols)
        with self.con.transaction(), self.con.cursor(name=f"mig_{abs(hash(table))}") as cur:
            cur.itersize = BATCH
            cur.execute(f'SELECT {sel} FROM "{self.schema}"."{table}"')
            while True:
                chunk = cur.fetchmany(BATCH)
                if not chunk:
                    return
                yield [tuple(convert(v) for v in r) for r in chunk]

    def close(self) -> None:
        self.con.close()


# =====================================================================
#  Microsoft SQL Server
# =====================================================================

def mssql_type(c: dict) -> str:
    t, n = c["DATA_TYPE"].lower(), c["CHARACTER_MAXIMUM_LENGTH"]
    if t in ("int", "bigint", "smallint"):
        return t.upper()
    if t == "tinyint":
        return "TINYINT UNSIGNED"
    if t == "bit":
        return "TINYINT(1)"
    if t in ("decimal", "numeric"):
        return f"DECIMAL({min(c['NUMERIC_PRECISION'] or 18, 65)},{min(c['NUMERIC_SCALE'] or 0, 30)})"
    if t == "money":
        return "DECIMAL(19,4)"
    if t == "smallmoney":
        return "DECIMAL(10,4)"
    if t == "float":
        return "DOUBLE"
    if t == "real":
        return "FLOAT"
    if t in ("char", "nchar"):
        return f"CHAR({n})" if n and 0 < n <= 255 else _len_type("VARCHAR", n)
    if t in ("varchar", "nvarchar"):
        return _len_type("VARCHAR", n)
    if t in ("text", "ntext", "xml", "sql_variant", "hierarchyid"):
        return "LONGTEXT"
    if t in ("binary", "varbinary"):
        return "LONGBLOB" if n is None or n < 0 or n > 65535 else f"VARBINARY({n})"
    if t in ("image", "timestamp", "rowversion"):
        return "LONGBLOB" if t == "image" else "BINARY(8)"
    if t == "date":
        return "DATE"
    if t == "smalldatetime":
        return "DATETIME"
    if t == "datetime":
        return "DATETIME(3)"
    if t in ("datetime2", "datetimeoffset"):
        return f"DATETIME({min(c['DATETIME_PRECISION'] if c['DATETIME_PRECISION'] is not None else 6, 6)})"
    if t == "time":
        return f"TIME({min(c['DATETIME_PRECISION'] if c['DATETIME_PRECISION'] is not None else 6, 6)})"
    if t == "uniqueidentifier":
        return "CHAR(36)"
    return "LONGTEXT"


class MssqlSource:
    kind = "SQL Server"

    def __init__(self, host: str, port: int, user: str, password: str, database: str, schema: str = "dbo") -> None:
        import pymssql
        self.schema = schema or "dbo"
        self.con = pymssql.connect(server=host, port=str(port or 1433), user=user, password=password,
                                   database=database, login_timeout=8, timeout=0, charset="UTF-8")
        self.label = f"{user}@{host}:{port or 1433}/{database} (schema {self.schema})"

    def _all(self, sql: str, args=()):
        cur = self.con.cursor()
        try:
            cur.execute(sql, args)
            return cur.fetchall()
        finally:
            cur.close()

    def _full(self, table: str) -> str:
        return f"[{self.schema.replace(']', ']]')}].[{table.replace(']', ']]')}]"

    def tables(self) -> list[tuple[str, int]]:
        names = [r[0] for r in self._all(
            "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA=%s AND TABLE_TYPE='BASE TABLE' "
            "ORDER BY TABLE_NAME", (self.schema,))]
        return [(n, self._all(f"SELECT COUNT_BIG(*) FROM {self._full(n)}")[0][0]) for n in names]

    def plan(self, table: str) -> dict:
        keys = ("COLUMN_NAME", "DATA_TYPE", "CHARACTER_MAXIMUM_LENGTH", "NUMERIC_PRECISION", "NUMERIC_SCALE",
                "IS_NULLABLE", "COLUMN_DEFAULT", "DATETIME_PRECISION")
        rows = self._all(
            f"SELECT {', '.join(keys)}, COLUMNPROPERTY(OBJECT_ID(QUOTENAME(TABLE_SCHEMA) + '.' + "
            "QUOTENAME(TABLE_NAME)), COLUMN_NAME, 'IsIdentity') FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION", (self.schema, table))
        cols = [dict(zip(keys + ("IDENTITY",), r)) for r in rows]
        pk = [r[0] for r in self._all(
            "SELECT k.COLUMN_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS t "
            "JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE k ON k.CONSTRAINT_NAME=t.CONSTRAINT_NAME "
            "AND k.TABLE_SCHEMA=t.TABLE_SCHEMA AND k.TABLE_NAME=t.TABLE_NAME "
            "WHERE t.CONSTRAINT_TYPE='PRIMARY KEY' AND t.TABLE_SCHEMA=%s AND t.TABLE_NAME=%s "
            "ORDER BY k.ORDINAL_POSITION", (self.schema, table))]
        idx_rows = self._all(
            "SELECT i.name, i.is_unique, c.name FROM sys.indexes i "
            "JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id "
            "JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id "
            "WHERE i.object_id=OBJECT_ID(%s) AND i.is_primary_key=0 AND i.type>0 AND ic.is_included_column=0 "
            "ORDER BY i.name, ic.key_ordinal", (self._full(table),))
        idx: dict[str, tuple[str, bool, list]] = {}
        for name, uniq, col in idx_rows:
            idx.setdefault(name, (name, bool(uniq), []))[2].append(col)
        fk_rows = self._all(
            "SELECT fk.name, pc.name, rt.name, rc.name, fk.update_referential_action_desc, "
            "fk.delete_referential_action_desc FROM sys.foreign_keys fk "
            "JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id=fk.object_id "
            "JOIN sys.columns pc ON pc.object_id=fkc.parent_object_id AND pc.column_id=fkc.parent_column_id "
            "JOIN sys.tables rt ON rt.object_id=fkc.referenced_object_id "
            "JOIN sys.columns rc ON rc.object_id=fkc.referenced_object_id AND rc.column_id=fkc.referenced_column_id "
            "WHERE fk.parent_object_id=OBJECT_ID(%s) ORDER BY fk.name, fkc.constraint_column_id",
            (self._full(table),))
        ids: dict[str, int] = {}
        fks = [dict(id=ids.setdefault(name, len(ids) + 1), ref=ref, col=col, refcol=refcol,
                    upd=RULES.get(upd, "RESTRICT"), dele=RULES.get(dele, "RESTRICT"))
               for name, col, ref, refcol, upd, dele in fk_rows]
        indexed = set(pk) | {c for _, _, ic in idx.values() for c in ic}
        defs, types = [], {}
        for c in cols:
            name = c["COLUMN_NAME"]
            ty = _index_type_fix(mssql_type(c), name in indexed)
            types[name] = ty
            auto = bool(c["IDENTITY"]) and len(pk) == 1 and name in pk
            defs.append(_column_def(name, ty, c["IS_NULLABLE"] == "YES", name in pk, auto, c["COLUMN_DEFAULT"]))
        if pk:
            defs.append(f"PRIMARY KEY ({', '.join(q(x) for x in pk)})")
        return dict(columns=[c["COLUMN_NAME"] for c in cols], defs=defs, indexes=list(idx.values()), fks=fks,
                    types=types)

    def rows(self, table: str):
        cols = [r[0] for r in self._all(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
            "ORDER BY ORDINAL_POSITION", (self.schema, table))]
        cur = self.con.cursor()
        try:
            cur.execute(f"SELECT {', '.join('[' + c.replace(']', ']]') + ']' for c in cols)} FROM {self._full(table)}")
            while True:
                chunk = cur.fetchmany(BATCH)
                if not chunk:
                    return
                yield [tuple(convert(v) for v in r) for r in chunk]
        finally:
            cur.close()

    def close(self) -> None:
        self.con.close()
