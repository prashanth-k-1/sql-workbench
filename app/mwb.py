"""Open MySQL Workbench model files (.mwb) as SQL Practice models.

A .mwb is a zip; inside, document.mwb.xml holds Workbench's object tree ("GRT"):
  workbench.Document → physicalModels → catalog → schemata (db.mysql.Schema)
     → tables (db.mysql.Table) → columns / indices / foreignKeys,  views, routines, triggers
  and diagrams with workbench.physical.TableFigure boxes (left/top in pixels, link to their table).
Objects refer to each other by id (<link>), e.g. a foreign key's columns and referenced table.
The result is a normal model dict (see model.py); saving writes a .sqlmodel next to the .mwb."""

from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

import model

PX_PER_COL, PX_PER_ROW = 8.0, 22.0       # Workbench pixels → character cells for the canvas


def _kids(el, key: str):
    for c in el:
        if c.get("key") == key:
            return c
    return None


def _str(el, key: str, default: str = "") -> str:
    c = _kids(el, key)
    return (c.text or "") if c is not None else default


def _int(el, key: str, default: int = 0) -> int:
    try:
        return int(float(_str(el, key, str(default)) or default))
    except ValueError:
        return default


def _list(el, key: str) -> list:
    c = _kids(el, key)
    return list(c) if c is not None else []


def _type_name(link_text: str) -> str:
    """'com.mysql.rdbms.mysql.datatype.varchar' → 'VARCHAR'."""
    return (link_text or "").rsplit(".", 1)[-1].upper()


USER_TYPES = {"BOOLEAN": "TINYINT(1)", "BOOL": "TINYINT(1)", "INTEGER": "INT", "NUMERIC": "DECIMAL"}


def column_type(col, objects: dict) -> str:
    simple = _kids(col, "simpleType")
    user = _kids(col, "userType")
    if simple is not None and simple.text:
        base = _type_name(simple.text)
    elif user is not None and user.text:
        u = objects.get(user.text)
        if u is not None and _str(u, "sqlDefinition"):
            return _str(u, "sqlDefinition").upper()
        base = USER_TYPES.get(_type_name(user.text), _type_name(user.text))
        return base
    else:
        return "VARCHAR(45)"
    explicit = _str(col, "datatypeExplicitParams").strip()
    length, prec, scale = _int(col, "length", -1), _int(col, "precision", -1), _int(col, "scale", -1)
    if explicit:
        t = base + explicit
    elif length > 0:
        t = f"{base}({length})"
    elif prec > 0 and scale >= 0 and base in ("DECIMAL", "NUMERIC", "FLOAT", "DOUBLE"):
        t = f"{base}({prec},{scale})"
    elif prec > 0 and base in ("DATETIME", "TIMESTAMP", "TIME"):
        t = f"{base}({prec})"
    else:
        t = base
    flags = [f.text.upper() for f in _list(col, "flags") if f.text]
    for f in ("UNSIGNED", "ZEROFILL"):
        if f in flags:
            t += " " + f
    return t


def _default(col) -> str:
    if _int(col, "defaultValueIsNull"):
        return ""
    d = _str(col, "defaultValue").strip()
    if d.upper() == "NULL":
        return ""
    return d          # kept as written in Workbench: 'text', 0, CURRENT_TIMESTAMP …


def parse(path: str | Path) -> dict:
    with zipfile.ZipFile(path) as z:
        name = next((n for n in z.namelist() if n.endswith("document.mwb.xml")), None)
        if not name:
            raise ValueError("This .mwb has no document.mwb.xml inside — is it a MySQL Workbench model?")
        root = ET.fromstring(z.read(name))
    objects = {el.get("id"): el for el in root.iter("value") if el.get("type") == "object" and el.get("id")}

    m = model.new_model(Path(path).stem)
    schemas = [el for el in root.iter("value") if el.get("struct-name") == "db.mysql.Schema"]
    if not schemas:
        raise ValueError("No schema found in this model.")
    multi = sum(1 for s in schemas if _list(s, "tables")) > 1
    col_names: dict[str, tuple[str, str]] = {}      # column id -> (table, column)
    table_ids: dict[str, str] = {}                  # table id -> table name
    fk_lists: dict[str, list] = {}                  # table id -> its foreign key objects
    for s in schemas:
        sname = _str(s, "name")
        for t in _list(s, "tables"):
            if t.get("struct-name") != "db.mysql.Table":
                continue
            tname = _str(t, "name")
            if multi and tname in m["tables"]:
                tname = f"{sname}_{tname}"
            table_ids[t.get("id")] = tname
            pk_cols: set[str] = set()
            for ix in _list(t, "indices"):
                if _str(ix, "indexType").upper() == "PRIMARY" or _int(ix, "isPrimary"):
                    for ic in _list(ix, "columns"):
                        ref = _kids(ic, "referencedColumn")
                        if ref is not None:
                            pk_cols.add(ref.text)
            cols = []
            for c in _list(t, "columns"):
                cname = _str(c, "name")
                col_names[c.get("id")] = (tname, cname)
                pk = c.get("id") in pk_cols
                cols.append(dict(name=cname, type=column_type(c, objects), pk=pk,
                                 nn=bool(_int(c, "isNotNull")) or pk, ai=bool(_int(c, "autoIncrement")),
                                 unique=False, default=_default(c)))
            idx = []
            for ix in _list(t, "indices"):
                kind = _str(ix, "indexType").upper()
                if kind == "PRIMARY" or _int(ix, "isPrimary") or kind in ("FULLTEXT", "SPATIAL"):
                    continue
                names = []
                for ic in _list(ix, "columns"):
                    ref = _kids(ic, "referencedColumn")
                    if ref is not None and ref.text in col_names:
                        names.append(col_names[ref.text][1])
                if names:
                    idx.append(dict(name=_str(ix, "name") or f"idx_{tname}_{len(idx) + 1}",
                                    unique=kind == "UNIQUE" or bool(_int(ix, "unique")), columns=names))
            m["tables"][tname] = {"columns": cols, "indexes": idx}
            fk_lists[t.get("id")] = _list(t, "foreignKeys")     # read after every table is known
        for kind, key in (("VIEW", "views"), ("PROCEDURE", "routines")):
            for o in _list(s, key):
                sql = _str(o, "sqlDefinition").strip()
                if not sql:
                    continue
                k = kind
                if key == "routines":
                    k = (_str(o, "routineType") or "procedure").upper()
                m["objects"].append(dict(kind=k, name=_str(o, "name"), sql=re.sub(r"\s+DEFINER\s*=\s*\S+", "", sql)))
        for t in _list(s, "tables"):
            for trg in _list(t, "triggers"):
                sql = _str(trg, "sqlDefinition").strip()
                if sql:
                    m["objects"].append(dict(kind="TRIGGER", name=_str(trg, "name"), sql=sql))
    # foreign keys, now that every column id is known
    for s in schemas:
        for t in _list(s, "tables"):
            tname = table_ids.get(t.get("id"))
            for fk in fk_lists.get(t.get("id"), []):
                src = [col_names.get(x.text) for x in _list(fk, "columns")]
                dst = [col_names.get(x.text) for x in _list(fk, "referencedColumns")]
                ref_t = _kids(fk, "referencedTable")
                ref_name = table_ids.get(ref_t.text) if ref_t is not None else None
                for a, b in zip(src, dst):
                    if a and b:
                        m["fks"].append(dict(name=_str(fk, "name") or f"fk_{tname}_{a[1]}", table=tname,
                                             column=a[1], ref_table=ref_name or b[0], ref_column=b[1],
                                             on_delete=(_str(fk, "deleteRule") or "RESTRICT").upper()))
    # box positions from the first diagram that shows the tables
    for fig in root.iter("value"):
        if fig.get("struct-name") != "workbench.physical.TableFigure":
            continue
        link = _kids(fig, "table")
        name = table_ids.get(link.text) if link is not None else None
        if name and name not in m["layout"]:
            try:
                x = float(_str(fig, "left", "0") or 0)
                y = float(_str(fig, "top", "0") or 0)
            except ValueError:
                continue
            m["layout"][name] = [max(0, int(x / PX_PER_COL)), max(0, int(y / PX_PER_ROW))]
    if schemas and not multi:
        m["name"] = _str(schemas[0], "name") or m["name"]
    return m
