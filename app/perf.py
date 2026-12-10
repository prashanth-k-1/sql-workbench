"""Performance dashboard, performance reports (sys schema) and the server variables browser."""

from __future__ import annotations

import time
from collections import deque

from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (Button, Checkbox, DataTable, Input, Label, Select, Sparkline, Static,
                             TabbedContent, TabPane)

import db
import design

SYSTEM = "('information_schema','performance_schema','mysql','sys')"


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# =====================================================================
#  Dashboard
# =====================================================================

CARDS = [
    # id, title, how to compute, format, help
    ("qps", "Queries / second", "rate:Questions", "{:.1f}", "statements the server ran"),
    ("sel", "SELECTs / second", "rate:Com_select", "{:.1f}", "reads"),
    ("dml", "Writes / second", "rate:Com_insert+Com_update+Com_delete+Com_replace", "{:.1f}",
     "INSERT + UPDATE + DELETE"),
    ("conn", "Connections", "value:Threads_connected", "{:.0f}", "programs connected now"),
    ("run", "Running now", "value:Threads_running", "{:.0f}", "connections busy at this moment"),
    ("rows", "Rows read / second", "rate:Innodb_rows_read", "{:.0f}", "rows InnoDB looked at"),
    ("in", "Network in / s", "rate:Bytes_received", "bytes", "data sent to MySQL"),
    ("out", "Network out / s", "rate:Bytes_sent", "bytes", "data MySQL sent back"),
    ("hit", "Buffer pool hit %", "hit", "{:.2f}%", "reads served from memory (aim ≥ 99%)"),
    ("tmp", "Temp tables on disk / s", "rate:Created_tmp_disk_tables", "{:.2f}",
     "big GROUP BY/ORDER BY spilling to disk"),
    ("slow", "Slow queries (total)", "value:Slow_queries", "{:.0f}", "longer than long_query_time"),
    ("scan", "Full scans / second", "rate:Select_scan", "{:.1f}", "SELECTs that read a whole table"),
]


class Card(Vertical):
    def __init__(self, cid: str, title: str, help_: str) -> None:
        super().__init__(id=f"card-{cid}", classes="card")
        self.cid, self.title_text, self.help_text = cid, title, help_

    def compose(self) -> ComposeResult:
        yield Static(Text(self.title_text, style="bold"))
        yield Static("…", classes="big")
        yield Sparkline([0], summary_function=max)
        yield Static(Text(self.help_text, style="dim"))


class DashboardPane(TabPane):
    def __init__(self) -> None:
        super().__init__("📈 Dashboard", id="dashboard-pane")
        self.prev: dict | None = None
        self.prev_t = 0.0
        self.series = {c[0]: deque([0.0], maxlen=90) for c in CARDS}

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar"):
            yield Static(" Live, updated every second · last 90 seconds · ", classes="pageinfo")
            yield Button("⏸ Pause", id="d-pause", compact=True)
            yield Static("", id="d-info", classes="pageinfo")
        with Grid(id="cards"):
            for cid, title, _how, _fmt, help_ in CARDS:
                yield Card(cid, title, help_)

    def on_mount(self) -> None:
        self.paused = False
        self.timer = self.set_interval(1.0, self.tick)
        self.tick()

    @on(Button.Pressed, "#d-pause")
    def pause(self, event: Button.Pressed) -> None:
        self.paused = not self.paused
        event.button.label = "▶ Resume" if self.paused else "⏸ Pause"

    def tick(self) -> None:
        if not self.paused:
            self.sample()

    @work(thread=True, exclusive=True, group="dash")
    def sample(self) -> None:
        try:
            _, rows = db.query("SHOW GLOBAL STATUS")
        except Exception as e:
            self.app.call_from_thread(self.query_one("#d-info", Static).update, Text(str(e)[:80], style="red"))
            return
        self.app.call_from_thread(self.update_cards, {k: v for k, v in rows}, time.time())

    def update_cards(self, st: dict, now: float) -> None:
        def num(k):
            try:
                return float(st.get(k, 0) or 0)
            except ValueError:
                return 0.0
        for cid, _t, how, fmt, _h in CARDS:
            if how.startswith("value:"):
                v = num(how[6:])
            elif how == "hit":
                req, disk = num("Innodb_buffer_pool_read_requests"), num("Innodb_buffer_pool_reads")
                v = 100.0 if req == 0 else 100.0 * (1 - disk / req)
            else:
                keys = how[5:].split("+")
                if not self.prev:
                    v = 0.0
                else:
                    dt = max(now - self.prev_t, 0.001)
                    v = sum(num(k) - float(self.prev.get(k, 0) or 0) for k in keys) / dt
            series = self.series[cid]
            series.append(v)
            card = self.query_one(f"#card-{cid}", Card)
            card.query_one(".big", Static).update(Text(human_bytes(v) + "/s" if fmt == "bytes" else fmt.format(v),
                                                       style="bold " + design.BLUE))
            card.query_one(Sparkline).data = list(series)
        up = int(num("Uptime"))
        self.query_one("#d-info", Static).update(
            f" server up {up // 86400}d {up % 86400 // 3600}h {up % 3600 // 60}m · {int(num('Questions'))} queries since start")
        self.prev, self.prev_t = st, now


# =====================================================================
#  Performance reports (sys schema)
# =====================================================================

REPORTS = [
    # title, sql, column holding the database name (for "only my databases"), explanation
    ("Slowest statements (total time)",
     "SELECT query, db, exec_count, total_latency, avg_latency, rows_sent_avg, rows_examined_avg, full_scan "
     "FROM sys.statement_analysis", "db",
     "Every kind of statement the server has run, the ones that took the most time in total first. "
     "rows_examined_avg much bigger than rows_sent_avg usually means a missing index."),
    ("Statements doing full table scans",
     "SELECT query, db, exec_count, no_index_used_count, no_good_index_used_count, rows_sent_avg, "
     "rows_examined_avg FROM sys.statements_with_full_table_scans", "db",
     "Statements that read whole tables because no index helped. Add an index on their WHERE/JOIN columns."),
    ("Statements with errors or warnings",
     "SELECT query, db, exec_count, errors, error_pct, warnings, warning_pct "
     "FROM sys.statements_with_errors_or_warnings", "db",
     "Statements that failed or produced warnings, most often first."),
    ("Statements using temporary tables",
     "SELECT query, db, exec_count, memory_tmp_tables, disk_tmp_tables, tmp_tables_to_disk_pct "
     "FROM sys.statements_with_temp_tables", "db",
     "GROUP BY / DISTINCT / UNION that needed a temporary table; 'disk' ones are the slow kind."),
    ("Statements that sort",
     "SELECT query, db, exec_count, avg_rows_sorted, sort_merge_passes, sorts_using_scans "
     "FROM sys.statements_with_sorting", "db",
     "ORDER BY that MySQL had to sort itself. An index in ORDER BY order avoids sorting."),
    ("Hot tables (reads/writes per table)",
     "SELECT table_schema, table_name, rows_fetched, rows_inserted, rows_updated, rows_deleted, "
     "io_read, io_write FROM sys.schema_table_statistics", "table_schema",
     "Which tables are used most."),
    ("Tables read by full scans",
     "SELECT object_schema, object_name, rows_full_scanned, latency "
     "FROM sys.schema_tables_with_full_table_scans", "object_schema",
     "Tables that are often read completely — candidates for an index."),
    ("Index usage",
     "SELECT table_schema, table_name, index_name, rows_selected, rows_inserted, rows_updated, rows_deleted "
     "FROM sys.schema_index_statistics", "table_schema",
     "How much each index is actually used."),
    ("Unused indexes",
     "SELECT object_schema, object_name, index_name FROM sys.schema_unused_indexes", "object_schema",
     "Indexes no query has used since the server started. They still slow down writes. "
     "(Only meaningful after the server has run a while.)"),
    ("Redundant indexes",
     "SELECT table_schema, table_name, redundant_index_name, redundant_index_columns, dominant_index_name, "
     "sql_drop_index FROM sys.schema_redundant_indexes", "table_schema",
     "Indexes fully covered by another index — safe to drop with the SQL shown."),
    ("Memory use by area",
     "SELECT event_name, current_count, current_alloc, current_avg_alloc, high_alloc "
     "FROM sys.memory_global_by_current_bytes LIMIT 50", None,
     "Where the server's memory is going right now."),
    ("Activity per user",
     "SELECT user, statements, statement_latency, statement_avg_latency, table_scans, file_ios, "
     "current_connections, total_connections, unique_hosts FROM sys.user_summary", None,
     "Work done by each MySQL user."),
    ("What MySQL waits on",
     "SELECT events, total, total_latency, avg_latency, max_latency FROM sys.waits_global_by_latency LIMIT 30",
     None, "Time spent waiting for disk, locks, etc."),
    ("Lock waits right now",
     "SELECT wait_age, locked_table, locked_type, waiting_query, blocking_query, blocking_pid, "
     "sql_kill_blocking_query FROM sys.innodb_lock_waits", None,
     "Queries stuck waiting for another transaction's lock. Empty is good."),
]


class ReportsPane(TabPane):
    def __init__(self) -> None:
        super().__init__("📊 Reports", id="reports-pane")

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar"):
            yield Select([(r[0], i) for i, r in enumerate(REPORTS)], value=0, allow_blank=False, compact=True,
                         id="rp-pick")
            yield Checkbox("Only my databases", True, id="rp-mine", compact=True)
            yield Button("↻ Refresh", id="rp-refresh", compact=True)
            yield Button("Reset statistics…", id="rp-reset", compact=True, variant="error")
        yield Static("", id="rp-help", classes="status")
        yield DataTable(id="rp-grid", zebra_stripes=True, cursor_type="row", classes="rgrid")
        yield Static("", id="rp-row", classes="status")

    def on_mount(self) -> None:
        self.load()

    @on(Select.Changed, "#rp-pick")
    @on(Checkbox.Changed, "#rp-mine")
    @on(Button.Pressed, "#rp-refresh")
    def load(self) -> None:
        idx = self.query_one("#rp-pick", Select).value
        title, sql, dbcol, help_ = REPORTS[idx]
        if dbcol and self.query_one("#rp-mine", Checkbox).value:
            if " LIMIT " in sql:
                sql = sql.replace(" LIMIT ", f" WHERE {dbcol} NOT IN {SYSTEM} LIMIT ")
            else:
                sql += f" WHERE {dbcol} IS NOT NULL AND {dbcol} NOT IN {SYSTEM}"
        if " LIMIT " not in sql:
            sql += " LIMIT 500"
        self.query_one("#rp-help", Static).update(Text(help_, style="dim"))
        g = self.query_one("#rp-grid", DataTable)
        g.clear(columns=True)
        try:
            cols, rows = db.query(sql)
        except Exception as e:
            self.query_one("#rp-help", Static).update(Text(f"{e}", style="red"))
            return
        self.rows, self.cols = rows, cols
        g.add_columns(*cols)
        for r in rows:
            g.add_row(*[Text("NULL", style="dim") if v is None else (str(v)[:70] + "…" if len(str(v)) > 70 else str(v))
                        for v in r])
        if not rows:
            self.query_one("#rp-row", Static).update(Text("Nothing to show yet — run some queries first.", style="dim"))

    @on(DataTable.RowHighlighted, "#rp-grid")
    def row_hi(self, event: DataTable.RowHighlighted) -> None:
        if event.cursor_row is None or not getattr(self, "rows", None):
            return
        r = self.rows[event.cursor_row]
        self.query_one("#rp-row", Static).update(Text(
            "\n".join(f"{c}: {v}" for c, v in zip(self.cols, r) if isinstance(v, str) and len(v) > 40)
            or "", style=""))

    @on(Button.Pressed, "#rp-reset")
    def reset(self) -> None:
        from workbench import ConfirmScreen

        def go(yes):
            if yes:
                try:
                    db.execute("CALL sys.ps_truncate_all_tables(FALSE)")
                    self.app.notify("Statistics reset — reports start counting from now")
                except Exception as e:
                    self.app.notify(str(e), severity="error")
                self.load()
        self.app.push_screen(ConfirmScreen("Reset performance statistics?",
                                           "Empties the counters behind these reports (server-wide). Your data "
                                           "is not touched. Useful before measuring one query.",
                                           "Reset"), go)


# =====================================================================
#  Server variables
# =====================================================================

VAR_HELP = {
    "max_connections": "How many programs can be connected at once.",
    "innodb_buffer_pool_size": "Memory for caching table data and indexes. The most important setting for speed.",
    "long_query_time": "Seconds after which a query counts as 'slow' (and goes into the slow log if it's on).",
    "slow_query_log": "ON = write slow queries to a log file.",
    "sql_mode": "How strict MySQL is about bad or missing data.",
    "autocommit": "ON = every statement is saved at once; OFF = you must COMMIT.",
    "time_zone": "Time zone used for NOW() and TIMESTAMP columns.",
    "character_set_server": "Default text encoding for new databases.",
    "collation_server": "Default sorting/comparison rules for text.",
    "event_scheduler": "ON = scheduled events run.",
    "max_allowed_packet": "Largest single statement/row that can be sent.",
    "wait_timeout": "Seconds before an idle connection is closed.",
    "transaction_isolation": "How much transactions see of each other's unfinished changes.",
    "general_log": "ON = log every statement (very verbose; for debugging).",
    "local_infile": "Allow LOAD DATA LOCAL INFILE from the client's files.",
    "sort_buffer_size": "Memory per sort; bigger helps big ORDER BY.",
    "tmp_table_size": "Biggest in-memory temp table before it goes to disk.",
    "max_heap_table_size": "Biggest MEMORY table (also limits in-memory temp tables).",
    "default_storage_engine": "Engine for new tables (InnoDB).",
    "lower_case_table_names": "Whether table names are case-sensitive.",
    "explain_format": "Default output of EXPLAIN.",
    "require_secure_transport": "ON = refuse connections that aren't encrypted.",
    "port": "Network port MySQL listens on.",
    "datadir": "Folder where MySQL keeps the databases.",
    "log_error": "File where MySQL writes errors and startup messages.",
    "version": "MySQL version.",
    "innodb_flush_log_at_trx_commit": "1 = safest (every commit hits disk); 2/0 = faster but can lose ~1s on a crash.",
    "binlog_expire_logs_seconds": "How long binary logs (used for replication/recovery) are kept.",
    "default_password_lifetime": "Days before passwords expire (0 = never).",
    "max_execution_time": "Milliseconds after which SELECTs are stopped (0 = no limit).",
}


class VariablesPane(TabPane):
    def __init__(self) -> None:
        super().__init__("🎛 Variables", id="variables-pane")

    def compose(self) -> ComposeResult:
        with Horizontal(classes="toolbar"):
            yield Input(placeholder="search variables (e.g. buffer, timeout, log)…", id="v-search", compact=True)
            yield Checkbox("Only ones with an explanation", False, id="v-explained", compact=True)
            yield Button("✎ Change value…", id="v-edit", compact=True)
            yield Button("↻", id="v-refresh", compact=True)
        with TabbedContent(id="v-tabs"):
            with TabPane("System variables (settings)", id="v-sys"):
                yield DataTable(id="v-sysgrid", zebra_stripes=True, cursor_type="row", classes="rgrid")
            with TabPane("Status variables (counters)", id="v-stat"):
                yield DataTable(id="v-statgrid", zebra_stripes=True, cursor_type="row", classes="rgrid")
        yield Static("", id="v-help", classes="status")

    def on_mount(self) -> None:
        self.load()

    @on(Button.Pressed, "#v-refresh")
    def load(self) -> None:
        try:
            _, self.sysvars = db.query(
                "SELECT g.VARIABLE_NAME, g.VARIABLE_VALUE, COALESCE(i.VARIABLE_SOURCE,''), "
                "COALESCE(i.MIN_VALUE,''), COALESCE(i.MAX_VALUE,'') FROM performance_schema.global_variables g "
                "LEFT JOIN performance_schema.variables_info i USING (VARIABLE_NAME) ORDER BY g.VARIABLE_NAME")
            _, self.statvars = db.query("SHOW GLOBAL STATUS")
        except Exception as e:
            self.query_one("#v-help", Static).update(Text(str(e), style="red"))
            return
        self.fill()

    @on(Input.Changed, "#v-search")
    @on(Checkbox.Changed, "#v-explained")
    def fill(self) -> None:
        needle = self.query_one("#v-search", Input).value.lower().strip()
        only = self.query_one("#v-explained", Checkbox).value
        g = self.query_one("#v-sysgrid", DataTable)
        g.clear(columns=True)
        g.add_columns("Name", "Value", "Set by", "Min", "Max", "What it means")
        self.sys_shown = [r for r in self.sysvars if needle in r[0].lower() and (not only or r[0] in VAR_HELP)]
        for name, val, src, mn, mx in self.sys_shown:
            g.add_row(Text(name, style="bold" if name in VAR_HELP else ""), str(val)[:60],
                      Text(src.lower(), style="yellow" if src not in ("COMPILED", "") else "dim"),
                      str(mn)[:12], str(mx)[:20], Text(VAR_HELP.get(name, ""), style="dim"))
        g2 = self.query_one("#v-statgrid", DataTable)
        g2.clear(columns=True)
        g2.add_columns("Name", "Value")
        for name, val in self.statvars:
            if needle in name.lower():
                g2.add_row(name, str(val))

    @on(DataTable.RowHighlighted, "#v-sysgrid")
    def hi(self, event: DataTable.RowHighlighted) -> None:
        if event.cursor_row is None or not self.sys_shown:
            return
        name, val, src, mn, mx = self.sys_shown[event.cursor_row]
        self.query_one("#v-help", Static).update(Text.assemble(
            (name, "bold"), f" = {val}\n", (VAR_HELP.get(name, "No explanation here — see the MySQL manual."), "dim"),
            (f"\nSet by: {src.lower()}" + ("  (changed with SET PERSIST)" if src == "PERSISTED" else ""), "dim")))

    @on(Button.Pressed, "#v-edit")
    def edit(self) -> None:
        g = self.query_one("#v-sysgrid", DataTable)
        if self.query_one("#v-tabs", TabbedContent).active != "v-sys" or g.cursor_row is None or not self.sys_shown:
            self.app.notify("Pick a system variable first", severity="warning")
            return
        name, val, *_ = self.sys_shown[g.cursor_row]

        def done(res):
            if not res:
                return
            value, scope = res
            v = value if value.replace(".", "", 1).lstrip("-").isdigit() or value.upper() in ("ON", "OFF", "DEFAULT") \
                else db.lit(value)
            sql = f"SET {scope} {name} = {v}"
            try:
                db.execute(sql)
                self.app.notify(f"✓ {sql}")
            except Exception as e:
                self.app.notify(f"{e}", severity="error", timeout=10)
            self.load()
        self.app.push_screen(VarScreen(name, str(val)), done)


class VarScreen(ModalScreen[tuple | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, name: str, value: str) -> None:
        super().__init__()
        self.var_name, self.value = name, value

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog wide"):
            yield Static(f"[b]Change {self.var_name}[/b]")
            yield Static(Text(VAR_HELP.get(self.var_name, ""), style="dim"))
            yield Label("New value")
            yield Input(self.value, id="vv-value")
            yield Label("How long should it last?")
            yield Select([("Until MySQL restarts (SET GLOBAL)", "GLOBAL"),
                          ("Permanently — survives restarts (SET PERSIST)", "PERSIST"),
                          ("Only for my next restart (SET PERSIST_ONLY, for read-only settings)", "PERSIST_ONLY")],
                         value="GLOBAL", allow_blank=False, id="vv-scope")
            yield Static("Some settings can't change while MySQL runs; use PERSIST_ONLY and then Restart on the "
                         "⚙ Server page. DEFAULT puts back the built-in value.", classes="msg")
            with Horizontal(classes="buttons"):
                yield Button("Apply", variant="primary", id="vv-ok")
                yield Button("Cancel", id="vv-cancel")

    @on(Button.Pressed, "#vv-ok")
    def ok(self) -> None:
        self.dismiss((self.query_one("#vv-value", Input).value.strip(), self.query_one("#vv-scope", Select).value))

    @on(Button.Pressed, "#vv-cancel")
    def cancel(self) -> None:
        self.dismiss(None)
