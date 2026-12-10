"""Workbench-style "Server Status" cards: General, Features, Directories & Logs, Security (TLS),
and Replication. Every value comes from plain SQL (SELECT @@var / SHOW STATUS / plugins)."""

from __future__ import annotations

import shutil

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

import db
import design


def _vars(names: list[str]) -> dict:
    _, rows = db.query("SHOW GLOBAL VARIABLES WHERE Variable_name IN (%s)" % ",".join(f"'{n}'" for n in names))
    return {k: v for k, v in rows}


def _status(names: list[str]) -> dict:
    _, rows = db.query("SHOW GLOBAL STATUS WHERE Variable_name IN (%s)" % ",".join(f"'{n}'" for n in names))
    return {k: v for k, v in rows}


def _card(title: str, rows: list[tuple[str, object, str]], note: str = "") -> Panel:
    t = Table.grid(padding=(0, 2))
    t.add_column(style=design.MUTED, no_wrap=True)
    t.add_column(overflow="fold")
    for label, value, style in rows:
        t.add_row(label, value if isinstance(value, Text) else Text(str(value), style=style))
    body = Group(t, Text(note, style=design.MUTED)) if note else t
    return Panel(body, title=Text(title, style=f"bold {design.BLUE}"), title_align="left",
                 border_style=design.LAVENDER, padding=(0, 1))


def onoff(v) -> Text:
    on = str(v).upper() in ("ON", "1", "YES", "ACTIVE", "TRUE")
    return Text("● On" if on else "○ Off", style=design.GREEN if on else design.MUTED)


def dur(sec: int) -> str:
    return f"{sec // 86400}d {sec % 86400 // 3600}h {sec % 3600 // 60}m"


def build() -> list[Panel]:
    v = _vars(["version", "version_comment", "version_compile_os", "version_compile_machine", "hostname", "port",
               "socket", "basedir", "datadir", "tmpdir", "plugin_dir", "log_error", "general_log",
               "general_log_file", "slow_query_log", "slow_query_log_file", "long_query_time", "log_bin",
               "log_bin_basename", "server_id", "gtid_mode", "enforce_gtid_consistency", "performance_schema",
               "have_ssl", "require_secure_transport", "tls_version", "ssl_cert", "ssl_ca",
               "default_authentication_plugin", "authentication_policy", "character_set_server",
               "collation_server", "default_storage_engine", "max_connections", "innodb_buffer_pool_size",
               "read_only", "super_read_only", "event_scheduler", "local_infile", "sql_mode", "time_zone",
               "system_time_zone", "binlog_format", "binlog_expire_logs_seconds"])
    s = _status(["Uptime", "Threads_connected", "Threads_running", "Questions", "Slow_queries", "Connections",
                 "Aborted_connects", "Ssl_cipher", "Current_tls_version", "Max_used_connections",
                 "Innodb_buffer_pool_pages_total", "Innodb_buffer_pool_pages_free"])
    _, plug = db.query("SELECT PLUGIN_NAME, PLUGIN_STATUS FROM information_schema.PLUGINS")
    plugins = {n.lower(): st for n, st in plug}
    try:
        _, comps = db.query("SELECT component_urn FROM mysql.component")
        comps = [c[0] for c in comps]
    except Exception:
        comps = []

    up = int(s.get("Uptime", 0))
    general = _card("General", [
        ("Version", f"{v.get('version')}  ({v.get('version_comment')})", "bold"),
        ("Built for", f"{v.get('version_compile_os')} · {v.get('version_compile_machine')}", ""),
        ("Host", v.get("hostname"), ""),
        ("Port / socket", f"{v.get('port')}  ·  {v.get('socket')}", ""),
        ("Server id", v.get("server_id"), ""),
        ("Running for", dur(up), design.GREEN),
        ("Connections", f"{s.get('Threads_connected')} now · {s.get('Threads_running')} busy · "
                        f"peak {s.get('Max_used_connections')} of {v.get('max_connections')} allowed", ""),
        ("Queries so far", f"{s.get('Questions')}  ·  slow: {s.get('Slow_queries')}", ""),
        ("Failed logins", s.get("Aborted_connects"), ""),
        ("Default engine", v.get("default_storage_engine"), ""),
        ("Text encoding", f"{v.get('character_set_server')} / {v.get('collation_server')}", ""),
        ("Time zone", f"{v.get('time_zone')} (Mac: {v.get('system_time_zone')})", ""),
        ("Read-only", onoff(v.get("read_only")), ""),
    ], "General = who this server is and how busy it is.")

    def feat(name: str) -> Text:
        st = plugins.get(name)
        if st is None:
            return Text("not installed", style=design.MUTED)
        return onoff(st)

    features = _card("Server features", [
        ("Performance schema", onoff(v.get("performance_schema")), ""),
        ("Event scheduler", onoff(v.get("event_scheduler")), ""),
        ("Binary log", onoff(v.get("log_bin")), ""),
        ("GTIDs", onoff(v.get("gtid_mode")), ""),
        ("Password validation", Text("● On", style=design.GREEN)
         if any("validate_password" in c for c in comps) or plugins.get("validate_password") == "ACTIVE"
         else Text("○ Off", style=design.MUTED), ""),
        ("Semi-sync replication", feat("rpl_semi_sync_source"), ""),
        ("Audit log", feat("audit_log"), ""),
        ("Firewall", feat("mysql_firewall"), ""),
        ("Thread pool", feat("thread_pool"), ""),
        ("LOAD DATA LOCAL", onoff(v.get("local_infile")), ""),
        ("Plugins active", str(sum(1 for x in plugins.values() if x == "ACTIVE")), ""),
    ], "Enterprise-only features (audit, firewall, thread pool) show 'not installed' on the free Community server.")

    try:
        du = shutil.disk_usage(v.get("datadir") or "/")
        disk = f"{du.free / 1e9:.1f} GB free of {du.total / 1e9:.0f} GB"
    except OSError:
        disk = "(on another computer)"
    pages = int(s.get("Innodb_buffer_pool_pages_total") or 0)
    free = int(s.get("Innodb_buffer_pool_pages_free") or 0)
    dirs = _card("Directories & logs", [
        ("Install folder", v.get("basedir"), ""),
        ("Data folder", v.get("datadir"), ""),
        ("Disk space", disk, ""),
        ("Temp folder", v.get("tmpdir"), ""),
        ("Plugin folder", v.get("plugin_dir"), ""),
        ("Error log", v.get("log_error"), ""),
        ("General log", Text.assemble(onoff(v.get("general_log")), f"  {v.get('general_log_file')}"), ""),
        ("Slow query log", Text.assemble(onoff(v.get("slow_query_log")),
                                         f"  {v.get('slow_query_log_file')}  (over {float(v.get('long_query_time') or 0):g} s)"), ""),
        ("Buffer pool", f"{int(v.get('innodb_buffer_pool_size') or 0) / 1048576:.0f} MB, "
                        f"{100 - (free * 100 // pages if pages else 0)}% in use", ""),
    ], "The buffer pool is the memory where InnoDB keeps table and index pages it has read.")

    tls = s.get("Current_tls_version") or v.get("tls_version")
    security = _card("Security", [
        ("TLS (encryption)", Text("● available", style=design.GREEN) if v.get("have_ssl") == "YES"
         or v.get("ssl_cert") else Text("○ not set up", style=design.MUTED), ""),
        ("TLS versions", tls or "—", ""),
        ("Require TLS", onoff(v.get("require_secure_transport")), ""),
        ("Certificate", v.get("ssl_cert") or "—", ""),
        ("Login plugin", next((p for p in (v.get("authentication_policy") or "").split(",") if p and p != "*"),
                              v.get("default_authentication_plugin") or "caching_sha2_password (default)"), ""),
        ("SQL mode", (v.get("sql_mode") or "").replace(",", ", "), ""),
    ], "TLS encrypts what travels between an app and MySQL — important for servers on other machines.")

    return [general, features, dirs, security, replication(v)]


def replication(v: dict) -> Panel:
    rows: list[tuple[str, object, str]] = []
    try:
        _, binlog = db.query("SHOW BINARY LOG STATUS")
    except Exception:
        try:
            _, binlog = db.query("SHOW MASTER STATUS")
        except Exception:
            binlog = []
    if str(v.get("log_bin")).upper() == "ON" and binlog:
        f, pos = binlog[0][0], binlog[0][1]
        rows.append(("Binary log", f"writing {f} at position {pos}", ""))
        rows.append(("Format", f"{v.get('binlog_format')} · kept "
                               f"{int(v.get('binlog_expire_logs_seconds') or 0) // 86400} days", ""))
        try:
            _, logs = db.query("SHOW BINARY LOGS")
            total = sum(int(r[1]) for r in logs)
            rows.append(("Log files", f"{len(logs)} files · {total / 1048576:.1f} MB", ""))
        except Exception:
            pass
    else:
        rows.append(("Binary log", onoff("OFF"), ""))
    rows.append(("GTID mode", f"{v.get('gtid_mode')}  (consistency: {v.get('enforce_gtid_consistency')})", ""))

    role = "Source only (no replica connected to read from)"
    try:
        cols, rs = db.query("SHOW REPLICA STATUS")
    except Exception:
        cols, rs = [], []
    if rs:
        r = dict(zip(cols, rs[0]))
        role = "Replica — copies changes from another server"
        io, sq = r.get("Replica_IO_Running"), r.get("Replica_SQL_Running")
        rows += [("Source", f"{r.get('Source_User')}@{r.get('Source_Host')}:{r.get('Source_Port')}", ""),
                 ("Receiving (IO)", onoff(io), ""), ("Applying (SQL)", onoff(sq), ""),
                 ("Behind by", f"{r.get('Seconds_Behind_Source')} s", ""),
                 ("Last error", r.get("Last_Error") or r.get("Last_IO_Error") or "none",
                  "red" if r.get("Last_Error") or r.get("Last_IO_Error") else "")]
    try:
        _, reps = db.query("SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE COMMAND LIKE 'Binlog Dump%'")
        n = int(reps[0][0])
        if n:
            role = f"Source with {n} replica(s) connected"
    except Exception:
        pass
    rows.insert(0, ("This server is", role, "bold"))
    return _card("Replication", rows,
                 "Replication keeps a copy of this server on another one: the source writes every change to its "
                 "binary log, and each replica reads that log and replays it.")


def render() -> Group:
    cards = build()
    grid = Table.grid(expand=True, padding=(0, 1))
    grid.add_column(ratio=1)
    grid.add_column(ratio=1)
    for i in range(0, len(cards), 2):
        grid.add_row(cards[i], cards[i + 1] if i + 1 < len(cards) else Text(""))
    return Group(Text("Server status", style=f"bold {design.ORANGE}"), grid)
