"""Right-click menu for the 🗄 Database sidebar, like Workbench's schema navigator menus:
databases, tables, columns, views and routines each get Copy to clipboard / Send to SQL editor
submenus plus their own actions (Select rows, Set as current, Truncate, Drop, …)."""

from __future__ import annotations

import db
from db import q

PH = "<{%s}>"   # Workbench-style placeholder you replace with a real value


def table_sql(database: str, table: str, what: str) -> str:
    cols = [c["name"] for c in db.columns(database, table)]
    pk = db.primary_key(database, table) or cols[:1]
    t = f"{q(database)}.{q(table)}"
    if what == "name":
        return q(table)
    if what == "select":
        return f"SELECT {', '.join(q(c) for c in cols)}\nFROM {t};"
    if what == "insert":
        return (f"INSERT INTO {t}\n({', '.join(q(c) for c in cols)})\nVALUES\n"
                f"({', '.join(PH % c for c in cols)});")
    if what == "update":
        sets = ",\n".join(f"{q(c)} = {PH % c}" for c in cols if c not in pk)
        return f"UPDATE {t}\nSET\n{sets}\nWHERE {' AND '.join(f'{q(c)} = {PH % c}' for c in pk)};"
    if what == "delete":
        return f"DELETE FROM {t}\nWHERE {' AND '.join(f'{q(c)} = {PH % c}' for c in pk)};"
    if what == "create":
        return db.create_statement(database, table)
    raise ValueError(what)


def database_sql(database: str, what: str) -> str:
    if what == "name":
        return q(database)
    _, rows = db.query(f"SHOW CREATE DATABASE {q(database)}")
    return rows[0][1] + ";"


TABLE_TEXTS = [("name", "Name"), ("select", "SELECT all columns"), ("insert", "INSERT statement"),
               ("update", "UPDATE statement"), ("delete", "DELETE statement"), ("create", "CREATE statement")]


def items_for(data: tuple) -> tuple[str, list[tuple[str, str]]]:
    kind = data[0]
    if kind == "db":
        d = data[1]
        return f"Database {d}", [
            ("set_db", "● Set as current database"),
            ("copy", "⧉ Copy to clipboard ▸"), ("send", "✎ Send to SQL editor ▸"),
            ("new_table", "＋ New table…"), ("new_view", "＋ New view…"),
            ("new_proc", "＋ New stored procedure / function / trigger / event…"),
            ("er", "◇ ER diagram"), ("reverse", "⟲ Reverse engineer to a model"),
            ("import", "⇪ Import CSV…"), ("dump", "⤓ Backup to .sql…"), ("restore", "⤒ Restore from .sql…"),
            ("search", "🔍 Search objects…   F6"), ("search_data", "🔎 Search table data…"),
            ("refresh", "↻ Refresh"), ("drop_db", "✕ Delete database…")]
    if kind == "table":
        return f"Table {data[2]}", [
            ("select_rows", "▶ Select rows (first 1000)"), ("open", "▦ Open table (inspector / data)"),
            ("copy", "⧉ Copy to clipboard ▸"), ("send", "✎ Send to SQL editor ▸"),
            ("search_data", "🔎 Search table data…"), ("fill", "🎲 Fill with sample data…"),
            ("truncate", "⌫ Truncate (empty) table…"), ("drop_table", "✕ Drop table…"),
            ("refresh", "↻ Refresh all")]
    if kind == "col":
        return f"Column {data[2]}.{data[3]}", [
            ("copy_name", "⧉ Copy name"), ("send_name", "✎ Send name to SQL editor"),
            ("open", "▦ Open table")]
    if kind == "object":
        return f"{data[2].title()} {data[3]}", [
            ("open", "✎ Open / edit"), ("copy_name", "⧉ Copy name"), ("send_name", "✎ Send name to SQL editor"),
            ("copy_create", "⧉ Copy CREATE statement"), ("send_create", "✎ Send CREATE statement to SQL editor")]
    return "", []


def open_menu(app, data: tuple) -> None:
    from editor_tools import PickScreen
    title, items = items_for(data)
    if not items:
        return

    def picked(key: str | None) -> None:
        if key in ("copy", "send"):
            texts = TABLE_TEXTS if data[0] == "table" else [("name", "Name"), ("create", "CREATE statement")]
            verb = "Copy" if key == "copy" else "Send to SQL editor"
            app.push_screen(PickScreen(f"{verb}: {title}", texts),
                            lambda what: what and deliver(app, key, text_of(data, what)))
        elif key:
            act(app, data, key)
    app.push_screen(PickScreen(title, items), picked)


def text_of(data: tuple, what: str) -> str:
    kind = data[0]
    if kind == "db":
        return database_sql(data[1], what)
    if kind == "table":
        return table_sql(data[1], data[2], what)
    if kind == "col":
        return q(data[3])
    if kind == "object":
        return q(data[3]) if what == "name" else db.object_definition(data[1], data[2], data[3])
    return ""


def deliver(app, how: str, text: str) -> None:
    if how == "copy":
        from results import copy_text
        copy_text(app, text)
        app.notify("Copied to the clipboard")
        return
    send_to_editor(app, text)


def send_to_editor(app, text: str) -> None:
    if not app.current or app.editor.disabled:
        app.notify("Open a .sql file first (Files tab)", severity="warning")
        return
    work = app.query_one("#work")
    work.active = "editor-tab"
    ed = app.editor
    if "\n" in text:   # a whole statement goes on its own lines
        row, col = ed.cursor_location
        line = ed.document.get_line(row)
        if line.strip():
            ed.move_cursor((row, len(line)))
            text = "\n" + text
        if not text.endswith("\n"):
            text += "\n"
    ed.insert(text)
    ed.focus()


def act(app, data: tuple, key: str) -> None:
    from workbench import ConfirmScreen
    kind = data[0]
    if key == "set_db":
        app.set_db(data[1])
        app.notify(f"Now using {data[1]}")
    elif key in ("new_table", "er", "drop_db", "refresh"):
        app.post_db_node((key, data[1]) if key != "refresh" else ("refresh",))
    elif key in ("reverse", "import", "restore"):
        app.post_db_node((key, data[1]))
    elif key == "new_view":
        app.post_db_node(("new_object", data[1], "VIEW"))
    elif key == "new_proc":
        from editor_tools import PickScreen
        from workbench import OBJECT_KINDS
        kinds = [(k, f"{icon} {label}") for k, (icon, label) in OBJECT_KINDS.items() if k != "VIEW"]
        app.push_screen(PickScreen("Create what?", kinds),
                        lambda k: k and app.post_db_node(("new_object", data[1], k)))
    elif key == "dump":
        app.post_db_node(("backup", data[1]))
    elif key == "search":
        app.action_search_objects()
    elif key == "search_data":
        app.open_data_search(data[1], data[2] if kind == "table" else None)
    elif key == "open":
        if kind in ("table", "col"):
            app.open_table(data[1], data[2])
        else:
            app.post_db_node(data)
    elif key == "fill":
        import datagen
        datagen.ask(app, data[1], data[2])
    elif key == "select_rows":
        sql = f"SELECT * FROM {q(data[1])}.{q(data[2])} LIMIT 1000;"
        app.query_one("#work").active = "editor-tab"
        app.start_run(sql, f"Select rows: {data[2]}", None)
    elif key in ("copy_name", "send_name"):
        deliver(app, "copy" if key == "copy_name" else "send", text_of(data, "name"))
    elif key in ("copy_create", "send_create"):
        deliver(app, "copy" if key == "copy_create" else "send", text_of(data, "create"))
    elif key in ("truncate", "drop_table"):
        d, t = data[1], data[2]
        if key == "truncate":
            sql = f"TRUNCATE TABLE {q(d)}.{q(t)}"
            scr = ConfirmScreen(f"Empty {t}?", f"{sql};\n\nDeletes every row and resets AUTO_INCREMENT. "
                                               "The table itself stays.", "Empty table", danger=True)
        else:
            sql = f"DROP TABLE {q(d)}.{q(t)}"
            scr = ConfirmScreen(f"Delete table {t}?", f"{sql};\n\nThe table and all its rows are gone for good.",
                                "Delete table", danger=True, type_to_confirm=t)

        def go(yes) -> None:
            if not yes:
                return
            try:
                db.query(sql)
            except Exception as e:
                app.notify(str(e), severity="error")
                return
            app.notify(("Emptied " if key == "truncate" else "Deleted ") + t)
            app.refresh_db_tree()
        app.push_screen(scr, go)
