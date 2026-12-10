"""Replication setup, step by step (Server ▸ 🔁 Replication…).

Two sides:
  • on the SOURCE: a user that replicas log in as (REPLICATION SLAVE privilege);
  • on the REPLICA: CHANGE REPLICATION SOURCE TO … then START REPLICA.
Every step shows the exact SQL first (password hidden) and runs only after you confirm."""

from __future__ import annotations

from pymysql.converters import escape_string

import db

HIDDEN = "••••••"


def s(v: str) -> str:
    return "'" + escape_string(str(v)) + "'"


def source_user_sql(user: str, host: str, password: str) -> list[str]:
    acct = f"{s(user)}@{s(host or '%')}"
    return [f"CREATE USER IF NOT EXISTS {acct} IDENTIFIED BY {s(password)}",
            f"GRANT REPLICATION SLAVE ON *.* TO {acct}"]


def replica_sql(host: str, port: int | str, user: str, password: str, gtid: bool,
                log_file: str = "", log_pos: str = "", ssl: bool = True) -> list[str]:
    opts = [f"SOURCE_HOST = {s(host)}", f"SOURCE_PORT = {int(port or 3306)}", f"SOURCE_USER = {s(user)}",
            f"SOURCE_PASSWORD = {s(password)}"]
    if gtid:
        opts.append("SOURCE_AUTO_POSITION = 1")
    else:
        if not log_file or not str(log_pos).strip():
            raise ValueError("Without GTIDs, give the source's binary log file and position "
                             "(run SHOW BINARY LOG STATUS on the source).")
        opts += [f"SOURCE_LOG_FILE = {s(log_file)}", f"SOURCE_LOG_POS = {int(log_pos)}"]
    if ssl:
        opts.append("SOURCE_SSL = 1")
    # caching_sha2_password logins over plain TCP need the source's public key
    opts.append("GET_SOURCE_PUBLIC_KEY = 1")
    return ["CHANGE REPLICATION SOURCE TO\n  " + ",\n  ".join(opts), "START REPLICA"]


def shown(stmts: list[str], password: str) -> str:
    """The statements as the learner sees them — the password replaced by dots."""
    text = ";\n".join(stmts) + ";"
    return text.replace(s(password), s(HIDDEN)) if password else text


def is_replica() -> bool:
    try:
        _, rows = db.query("SHOW REPLICA STATUS")
        return bool(rows)
    except Exception:
        return False


def menu_items() -> list[tuple[str, str]]:
    items = [("src_user", "① On this server (the SOURCE): create a user replicas log in as…"),
             ("make_replica", "② Make this server a REPLICA of another server…"),
             ("explain", "? How replication works (plain words)")]
    if is_replica():
        items += [("start", "▶ START REPLICA"), ("stop", "■ STOP REPLICA"),
                  ("reset", "✕ Forget the source (STOP + RESET REPLICA ALL)…")]
    return items


EXPLAIN = (
    "Replication keeps a live copy of one MySQL server (the source) on another (the replica).\n\n"
    "1. The source writes every change into its binary log (already ON here).\n"
    "2. The replica logs in to the source as a special user with the REPLICATION SLAVE privilege.\n"
    "3. The replica's receiver thread (IO) copies new binary log events into its relay log; the applier "
    "thread (SQL) replays them, so the replica's data follows the source.\n"
    "4. With GTIDs ON (they are here) each change has a global id, so the replica finds its place "
    "by itself (SOURCE_AUTO_POSITION = 1). Without GTIDs you give a log file + position.\n\n"
    "Use it for: a read-only copy for reports, a hot standby, or a backup that doesn't slow the source.\n"
    "Before step ②, the replica should start with the same data as the source "
    "(restore a dump of the source first) and each server needs a different server_id.")


def open_menu(app, on_done=None) -> None:
    from editor_tools import PickScreen
    from workbench import ConfirmScreen, FormScreen

    def run(stmts: list[str], password: str, title: str) -> None:
        def go(yes) -> None:
            if not yes:
                return
            try:
                for st in stmts:
                    db.query(st)
            except Exception as e:
                app.notify(f"{title} failed: {e}", severity="error", timeout=10)
                return
            app.notify(f"✓ {title}")
            if on_done:
                on_done()
        app.push_screen(ConfirmScreen(title, shown(stmts, password) + "\n\nRun this on "
                                      f"{db.ACTIVE['name']}?", "Run", danger=True), go)

    def picked(k) -> None:
        if k == "explain":
            app.push_screen(ConfirmScreen("How replication works", EXPLAIN, "OK"))
        elif k == "src_user":
            def got(res) -> None:
                if not res or not res["user"].strip() or not res["pw"]:
                    if res is not None:
                        app.notify("User and password are needed", severity="warning")
                    return
                run(source_user_sql(res["user"].strip(), res["host"].strip(), res["pw"]), res["pw"],
                    "Create the replication user")
            app.push_screen(FormScreen("Replication user (on the source)", [
                ("user", "User name", "", "repl"),
                ("host", "Replica's address (% = anywhere)", "e.g. 192.168.1.20 or %", "%"),
                ("pw", "Password", "a strong password", "")],
                note="The replica logs in with this user to read the binary log.", button="Next…"), got)
        elif k == "make_replica":
            def got(res) -> None:
                if not res:
                    return
                try:
                    stmts = replica_sql(res["host"].strip(), res["port"], res["user"].strip(), res["pw"],
                                        res["gtid"].strip().lower() not in ("n", "no", "0", "off"),
                                        res["file"].strip(), res["pos"].strip(),
                                        res["ssl"].strip().lower() not in ("n", "no", "0", "off"))
                except ValueError as e:
                    app.notify(str(e), severity="error", timeout=10)
                    return
                if not res["host"].strip() or not res["user"].strip():
                    app.notify("Source address and user are needed", severity="warning")
                    return
                run(stmts, res["pw"], "Make this server a replica")
            app.push_screen(FormScreen("Make this server a replica", [
                ("host", "Source address", "the other server, e.g. 192.168.1.10", ""),
                ("port", "Source port", "", "3306"),
                ("user", "Replication user (from step ①)", "", "repl"),
                ("pw", "Password", "", ""),
                ("gtid", "Use GTIDs? (yes / no)", "", "yes"),
                ("file", "Binary log file (only without GTIDs)", "e.g. binlog.000003", ""),
                ("pos", "Position (only without GTIDs)", "e.g. 157", ""),
                ("ssl", "Encrypt the link (TLS)? (yes / no)", "", "yes")],
                note="This server will copy every change from the source. Load the source's data here first.",
                button="Next…"), got)
        elif k == "start":
            run(["START REPLICA"], "", "Start replica")
        elif k == "stop":
            run(["STOP REPLICA"], "", "Stop replica")
        elif k == "reset":
            run(["STOP REPLICA", "RESET REPLICA ALL"], "", "Forget the source")
    app.push_screen(PickScreen("🔁 Replication", menu_items()), picked)
